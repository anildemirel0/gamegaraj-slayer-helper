using System.Diagnostics;

namespace GHelper.Uniwill
{
    /// <summary>
    /// Watchdog for boost mode.
    ///
    /// While boost is on the EC holds the last written PWM, so a crashed or frozen
    /// G-Helper would leave the fans stuck. A second, idle copy of the executable
    /// ("fanguard &lt;pid&gt;") waits for a heartbeat and hands the fans back to the EC when
    /// the heartbeat stops or the parent process goes away.
    /// </summary>
    public static class UniwillFanGuard
    {
        public const string Command = "fanguard";

        private const int TIMEOUT_MS = 10000;
        private const int RETRY_MS = 30000;

        private static EventWaitHandle? _beat;
        private static Process? _process;
        private static long _retryAt;

        private static string EventName(int pid) => @"Local\GHelperFanBeat-" + pid;

        /// <summary>
        /// Send a heartbeat, starting the watchdog first if needed. Returns false when
        /// there is no watchdog; boost must not be used then. Not thread safe: only
        /// called by UniwillFan under its lock.
        /// </summary>
        public static bool Beat()
        {
            try
            {
                if (_process is null || _process.HasExited)
                {
                    if (Environment.TickCount64 < _retryAt) return false;
                    _retryAt = Environment.TickCount64 + RETRY_MS;

                    _process?.Dispose();
                    _process = null;

                    int pid = Environment.ProcessId;
                    _beat ??= new EventWaitHandle(false, EventResetMode.AutoReset, EventName(pid));
                    _process = Process.Start(new ProcessStartInfo(Environment.ProcessPath!, $"{Command} {pid}")
                    {
                        UseShellExecute = false,
                        CreateNoWindow = true
                    });
                    if (_process is null) return false;

                    Logger.WriteLine($"UniwillFanGuard: started (PID {_process.Id})");
                }

                return _beat!.Set();
            }
            catch (Exception ex)
            {
                Logger.WriteLine("UniwillFanGuard: " + ex.Message);
                return false;
            }
        }

        /// <summary>Entry point of the watchdog process.</summary>
        public static void Run(string[] args)
        {
            if (args.Length < 2 || !int.TryParse(args[1], out int pid)) return;

            // Assume boost is on until told otherwise: if the parent is already gone
            // there is nobody else left to clear it.
            bool armed = true;

            try
            {
                using var parent = Process.GetProcessById(pid);
                using var beat = EventWaitHandle.OpenExisting(EventName(pid));
                using var exited = new ManualResetEvent(false);
                parent.EnableRaisingEvents = true;
                parent.Exited += (_, _) => exited.Set();
                if (parent.HasExited) exited.Set();

                WaitHandle[] handles = { exited, beat };
                while (true)
                {
                    int signal = WaitHandle.WaitAny(handles, TIMEOUT_MS);
                    if (signal == 0) break;
                    if (signal == 1) { armed = true; continue; }
                    if (armed && Release("heartbeat lost")) armed = false;
                }
            }
            catch (Exception ex)
            {
                Logger.WriteLine("UniwillFanGuard: " + ex.Message);
            }

            for (int i = 0; armed && i < 10; i++)
            {
                if (Release("app exited")) return;
                Thread.Sleep(500);
            }
        }

        private static bool Release(string reason)
        {
            int mode = UniwillEC.Read(UniwillReg.MANUAL_FAN_CTRL);
            if (mode < 0) return false;
            if ((mode & UniwillReg.FAN_MODE_BOOST) == 0) return true;

            bool ok = UniwillFan.SetBoost(false);
            Logger.WriteLine($"UniwillFanGuard: {reason}, fans returned to EC (ok={ok})");
            return ok;
        }
    }
}
