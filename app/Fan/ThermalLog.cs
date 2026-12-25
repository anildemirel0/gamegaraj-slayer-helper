using GHelper.Mode;
using GHelper.Uniwill;
using System.Globalization;
using System.IO;
using System.Text;

namespace GHelper.Fan
{
    /// <summary>
    /// Records temperatures, fan speed and the applied PWM duty to a CSV file so a
    /// fan curve can be tuned from measurements instead of guesswork.
    ///
    /// This is strictly read-only: it samples the same EC registers the UI already
    /// polls, and never writes anything to the EC. Recording therefore cannot affect
    /// fan behaviour in any way.
    ///
    /// A row is appended every <see cref="IntervalSeconds"/> seconds and flushed
    /// immediately, so a crash or a forced shutdown still leaves a usable file.
    /// </summary>
    public static class ThermalLog
    {
        private static readonly object _lock = new();

        private static System.Timers.Timer? _timer;
        private static StreamWriter? _writer;
        private static string _currentFile = "";
        private static DateTime _startedAt;
        private static int _ticks;
        private static int _samples;

        /// <summary>How many past sessions are kept on disk.</summary>
        private const int KEEP_SESSIONS = 30;

        public static int IntervalSeconds
        {
            get => Math.Clamp(AppConfig.Get("thermal_interval", 5), 1, 60);
            set
            {
                // Only the stored value changes: the timer keeps running on its fixed
                // one-second heartbeat, and Tick() decides from that which seconds
                // become rows. Touching the timer interval here would break the
                // modulo below, because the tick count would no longer mean seconds.
                AppConfig.Set("thermal_interval", Math.Clamp(value, 1, 60));
            }
        }

        public static bool IsRecording
        {
            get { lock (_lock) return _timer is not null; }
        }

        public static string CurrentFile
        {
            get { lock (_lock) return _currentFile; }
        }

        public static int SampleCount
        {
            get { lock (_lock) return _samples; }
        }

        /// <summary>Time since recording started, for the live button caption.</summary>
        public static TimeSpan Elapsed
        {
            get { lock (_lock) return IsRecording ? DateTime.Now - _startedAt : TimeSpan.Zero; }
        }

        public static string Folder => Path.Combine(Logger.appPath, "thermal");

        public static bool Start()
        {
            lock (_lock)
            {
                if (_timer is not null) return true;

                try
                {
                    Directory.CreateDirectory(Folder);

                    string name = "thermal_" + DateTime.Now.ToString("yyyyMMdd_HHmmss") + ".csv";
                    string path = Path.Combine(Folder, name);

                    _writer = new StreamWriter(path, false, new UTF8Encoding(false)) { AutoFlush = true };
                    _writer.WriteLine("time,elapsed_s,cpu_c,gpu_c,cpu_rpm,gpu_rpm,pwm,duty_pct,mode,event");
                    _currentFile = path;

                    _startedAt = DateTime.Now;
                    _ticks = 0;
                    _samples = 0;

                    // Fixed one-second heartbeat, independent of the row interval: Tick()
                    // counts seconds and only writes a row every IntervalSeconds of them.
                    // Using IntervalSeconds here as well would multiply the two and make
                    // a 5 s setting record every 25 s.
                    _timer = new System.Timers.Timer(1000);
                    _timer.Elapsed += (_, _) => Tick();
                    _timer.Start();

                    Logger.WriteLine($"ThermalLog: recording to {path} every {IntervalSeconds}s");

                    WriteEvent("start");

                    PruneOldSessions();
                    return true;
                }
                catch (Exception ex)
                {
                    Logger.WriteLine("ThermalLog: can't start - " + ex.Message);
                    _writer?.Dispose();
                    _writer = null;
                    _timer = null;
                    return false;
                }
            }
        }

        public static void Stop()
        {
            lock (_lock)
            {
                if (_timer is null) return;

                try
                {
                    _timer.Stop();
                    _timer.Dispose();
                    _timer = null;

                    _writer?.Dispose();
                    _writer = null;
                    _currentFile = "";

                    Logger.WriteLine($"ThermalLog: stopped after {_samples} samples");
                }
                catch (Exception ex)
                {
                    Logger.WriteLine("ThermalLog: stop failed - " + ex.Message);
                }
            }
        }

        public static bool Toggle()
        {
            if (IsRecording)
            {
                Stop();
                return false;
            }

            return Start();
        }

        /// <summary>
        /// Adds a note to the current row. Used to mark mode changes and curve edits so
        /// the report shows what changed and when.
        /// </summary>
        public static void WriteEvent(string text)
        {
            lock (_lock)
            {
                if (_writer is null) return;

                string mode = SafeMode();
                string line = $"{DateTime.Now:HH:mm:ss},{ElapsedSeconds()},,,,,,,{mode},{Escape(text)}";

                try { _writer.WriteLine(line); }
                catch (Exception ex) { Logger.WriteLine("ThermalLog: write failed - " + ex.Message); }
            }
        }

        private static void Tick()
        {
            lock (_lock)
            {
                if (_writer is null) return;

                _ticks++;

                // A tick fires every second; only a full interval becomes a row, so a
                // short spike can still be captured by choosing a 1 s interval.
                if (_ticks % IntervalSeconds != 0) return;
            }

            // Sampling is done outside the lock: these are IOCTL round-trips to the EC
            // and holding the lock across them would stall WriteEvent(), which the UI
            // thread calls when a preset or mode change happens.
            string line;

            try
            {
                double? cpu = SampleCpu();
                double? gpu = SampleGpu();
                int cpuRpm = SampleFan(AsusFan.CPU);
                int gpuRpm = SampleFan(AsusFan.GPU);
                int pwm = UniwillFan.LastPwm;
                int duty = pwm > 0 ? (int)Math.Round(pwm * 100.0 / UniwillReg.PWM_MAX) : -1;

                line = string.Join(",",
                    DateTime.Now.ToString("HH:mm:ss"),
                    ElapsedSeconds().ToString(CultureInfo.InvariantCulture),
                    Num(cpu),
                    Num(gpu),
                    cpuRpm > 0 ? cpuRpm.ToString() : "",
                    gpuRpm > 0 ? gpuRpm.ToString() : "",
                    pwm > 0 ? pwm.ToString() : "",
                    duty >= 0 ? duty.ToString() : "",
                    SafeMode(),
                    "");
            }
            catch (Exception ex)
            {
                Logger.WriteLine("ThermalLog: sample failed - " + ex.Message);
                return;
            }

            lock (_lock)
            {
                // Stop() may have run while we were sampling.
                if (_writer is null) return;

                try
                {
                    _writer.WriteLine(line);
                    _samples++;
                }
                catch (Exception ex)
                {
                    Logger.WriteLine("ThermalLog: write failed - " + ex.Message);
                }
            }
        }

        private static int ElapsedSeconds()
        {
            try { return (int)(DateTime.Now - _startedAt).TotalSeconds; }
            catch { return 0; }
        }

        private static double? SampleCpu()
        {
            return SampleTemp(AsusACPI.Temp_CPU);
        }

        private static double? SampleGpu()
        {
            return SampleTemp(AsusACPI.Temp_GPU);
        }

        /// <summary>
        /// Reads a temperature straight from the EC via the ACPI shim.
        ///
        /// Deliberately not using HardwareControl.GetCPUTemp(): that one caches into
        /// static fields and mutates a shared throttle timestamp, and this runs on a
        /// timer thread while the UI thread may be reading the same fields. The shim
        /// below ends in a locked EC read, which is the same path the fan engine
        /// already uses from its own timer thread.
        /// </summary>
        private static double? SampleTemp(uint sensor)
        {
            try
            {
                if (Program.acpi is null) return null;

                int value = Program.acpi.DeviceGet(sensor);
                if (value > 0 && value < 125) return value;
            }
            catch { }

            return null;
        }

        /// <summary>Fan tachometer in RPM. The ACPI shim reports hundreds of RPM.</summary>
        private static int SampleFan(AsusFan fan)
        {
            try
            {
                if (Program.acpi is null) return 0;
                int value = Program.acpi.GetFan(fan);
                return value > 0 ? value * 100 : 0;
            }
            catch { return 0; }
        }

        private static string SafeMode()
        {
            try { return Modes.GetCurrentName() ?? ""; }
            catch { return ""; }
        }

        private static string Num(double? value) =>
            value is null ? "" : Math.Round(value.Value, 1).ToString(CultureInfo.InvariantCulture);

        private static string Escape(string text) =>
            text.Replace(',', ';').Replace('\r', ' ').Replace('\n', ' ');

        private static void PruneOldSessions()
        {
            try
            {
                foreach (var file in new DirectoryInfo(Folder).GetFiles("thermal_*.csv")
                             .OrderByDescending(f => f.LastWriteTime)
                             .Skip(KEEP_SESSIONS))
                {
                    file.Delete();
                }
            }
            catch (Exception ex)
            {
                Logger.WriteLine("ThermalLog: prune failed - " + ex.Message);
            }
        }

        /// <summary>All recorded sessions, newest first.</summary>
        public static List<FileInfo> Sessions()
        {
            try
            {
                if (!Directory.Exists(Folder)) return new List<FileInfo>();
                return new DirectoryInfo(Folder).GetFiles("thermal_*.csv")
                    .OrderByDescending(f => f.LastWriteTime).ToList();
            }
            catch { return new List<FileInfo>(); }
        }

        /// <summary>One parsed row of a recording.</summary>
        public class Row
        {
            public DateTime Time { get; set; }
            public int Elapsed { get; set; }
            public double? Cpu { get; set; }
            public double? Gpu { get; set; }
            public int CpuRpm { get; set; }
            public int GpuRpm { get; set; }
            public int Pwm { get; set; }
            public string Mode { get; set; } = "";
            public string Event { get; set; } = "";
        }

        /// <summary>Reads a session back for the report window. Bad lines are skipped.</summary>
        public static List<Row> Load(FileInfo file)
        {
            var rows = new List<Row>();

            try
            {
                if (!file.Exists) return rows;

                // The file is still open for writing while recording, so a shared read
                // is required or the report would fail on its own live file.
                using var stream = new FileStream(file.FullName, FileMode.Open, FileAccess.Read, FileShare.ReadWrite);
                using var reader = new StreamReader(stream);

                string? line = reader.ReadLine(); // header
                if (line is null) return rows;

                while ((line = reader.ReadLine()) is not null)
                {
                    string[] parts = line.Split(',');
                    if (parts.Length < 9) continue;

                    var row = new Row
                    {
                        Mode = parts[8],
                        Event = parts.Length > 9 ? parts[9] : "",
                    };

                    if (DateTime.TryParseExact(parts[0], "HH:mm:ss", CultureInfo.InvariantCulture,
                            DateTimeStyles.None, out var time))
                        row.Time = time;

                    int.TryParse(parts[1], out int elapsed);
                    row.Elapsed = elapsed;

                    row.Cpu = ParseDouble(parts[2]);
                    row.Gpu = ParseDouble(parts[3]);

                    int.TryParse(parts[4], out int cpuRpm);
                    int.TryParse(parts[5], out int gpuRpm);
                    int.TryParse(parts[6], out int pwm);

                    row.CpuRpm = cpuRpm;
                    row.GpuRpm = gpuRpm;
                    row.Pwm = pwm;

                    rows.Add(row);
                }
            }
            catch (Exception ex)
            {
                Logger.WriteLine("ThermalLog: can't read " + file.Name + " - " + ex.Message);
            }

            return rows;
        }

        private static double? ParseDouble(string text)
        {
            if (string.IsNullOrWhiteSpace(text)) return null;
            return double.TryParse(text, NumberStyles.Float, CultureInfo.InvariantCulture, out double value)
                ? value
                : null;
        }
    }
}
