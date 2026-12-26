using GHelper.Uniwill;
using System.Timers;

namespace GHelper.Uniwill
{
    /// <summary>
    /// Software fan curve engine for Uniwill EC laptops.
    ///
    /// Why this exists: on this firmware the EC's own fan table (0x0F00..0x0F5F) is
    /// present in RAM but completely ignored - writing all 16 duty slots to 200 changed
    /// nothing. The only working control point is the writable PWM pair at 0x1804 /
    /// 0x1809, which is reachable solely through the privileged WMI mailbox.
    ///
    /// So the curve is evaluated here, in software, and pushed as a PWM duty roughly
    /// once per second.
    ///
    /// The EC only honours that PWM reliably while boost (0x0751 bit6) is on; without it
    /// the curve is ignored below ~50 C. Boost also makes the EC hold the last value, so
    /// it has to be cleared whenever we stop driving the fans:
    ///
    ///   * mode without a curve, normal exit  -> <see cref="Stop"/>
    ///   * sleep, shutdown                    -> <see cref="Pause"/>
    ///   * crash, hang, kill                  -> <see cref="UniwillFanGuard"/>
    ///   * leftovers from a previous run      -> <see cref="SetBoost"/> at startup
    ///
    /// Boost on its own means full speed, so it is safe if the PWM write then fails.
    ///
    /// All curve points are the usual G-Helper 16-byte layout:
    ///   bytes 0..7  = temperature thresholds (C)
    ///   bytes 8..15 = duty percentage (0..100)
    /// </summary>
    public static class UniwillFan
    {
        private const int TICK_MS = 1000;

        // Fan spin-up is not linear in PWM. Measured on the Slayer X7T-5060 at a
        // steady ~60 C:
        //   PWM  40 -> ~1900 RPM     PWM 100 -> ~3400 RPM
        //   PWM  84 -> ~2800 RPM     PWM 150 -> ~4500 RPM
        //   PWM 200 -> ~5500 RPM
        // The curve stays close enough to linear that a straight mapping is fine;
        // the constants below only guard the ends.
        private const int PWM_FLOOR = 30;   // below this the fan may stall

        private static readonly object _lock = new();

        private static System.Timers.Timer? _timer;
        private static byte[]? _cpuCurve;
        private static byte[]? _gpuCurve;

        private static int _hysteresisUp = 3;
        private static int _hysteresisDown = 3;

        private static int _lastPwm = -1;
        private static int _lastAppliedTemp = -1;

        // Whatever the curve says, run at full speed when the CPU or GPU stays this hot,
        // and keep it until things have clearly cooled down so the fans do not hunt.
        private const int HOT_ON = 95;
        private const int HOT_OFF = 88;
        private const int HOT_TICKS = 3;
        private static int _hotTicks;
        private static bool _hot;

        private const int MAX_FAILURES = 5;
        private static int _consecutiveFailures;

        private static bool _ownershipLogged;

        // The EC ends boost after about an hour unless it is restarted.
        private const int BOOST_RENEW_MS = 50 * 60 * 1000;
        private const int PAUSE_MS = 60000;
        private static bool _boost;
        private static long _boostRenewAt;
        private static long _pausedUntil;

        /// <summary>Switch the EC boost bit, leaving the other fan mode bits alone.</summary>
        public static bool SetBoost(bool on)
        {
            int mode = UniwillEC.Read(UniwillReg.MANUAL_FAN_CTRL);
            if (mode < 0) return false;

            int value = on ? mode | UniwillReg.FAN_MODE_BOOST : mode & ~UniwillReg.FAN_MODE_BOOST;
            return value == mode || UniwillEC.Write(UniwillReg.MANUAL_FAN_CTRL, value);
        }

        /// <summary>
        /// Hand the fans to the EC before sleep or shutdown. Driving resumes with
        /// <see cref="Refresh"/>, or by itself after a minute if nothing happened.
        /// </summary>
        public static void Pause()
        {
            lock (_lock)
            {
                if (_timer is null) return;
                _pausedUntil = Environment.TickCount64 + PAUSE_MS;
                _boost = false;
                Logger.WriteLine($"UniwillFan: paused (ok={SetBoost(false)})");
            }
        }

        /// <summary>True when the curve engine is actually driving the fans.</summary>
        public static bool IsRunning
        {
            get { lock (_lock) return _timer is not null; }
        }

        /// <summary>
        /// The PWM duty most recently pushed to the EC, or -1 before the first write.
        /// Exposed for the thermal log, which records what the curve engine decided.
        /// </summary>
        public static int LastPwm
        {
            get { lock (_lock) return _lastPwm; }
        }

        /// <summary>
        /// True when fan control is possible at all: the EC node is present and the
        /// mailbox is usable (i.e. G-Helper is elevated).
        /// </summary>
        public static bool IsSupported
        {
            get { return UniwillEC.IsConnected && UniwillMailbox.IsAvailable; }
        }

        /// <summary>Human readable reason why fan control is unavailable, or null.</summary>
        public static string? UnsupportedReason
        {
            get
            {
                if (!UniwillEC.IsConnected) return "Uniwill EC not found";
                if (!UniwillMailbox.IsAvailable) return "Fan control requires administrator";
                return null;
            }
        }

        /// <summary>
        /// Start (or update) the curve engine. Both curves use the standard G-Helper
        /// layout. Passing null for the GPU curve means "follow the CPU curve", which
        /// matches this chassis: the two PWM channels are not independent - writing
        /// 200/40 produced ~195/195, so a single effective curve drives both fans.
        /// </summary>
        public static bool Start(byte[]? cpuCurve, byte[]? gpuCurve, int hysteresisUp, int hysteresisDown)
        {
            if (!IsSupported)
            {
                Logger.WriteLine("UniwillFan: cannot start - " + UnsupportedReason);
                return false;
            }

            if (cpuCurve is null || cpuCurve.Length != 16 || cpuCurve.All(b => b == 0))
            {
                Logger.WriteLine("UniwillFan: invalid CPU curve");
                return false;
            }

            lock (_lock)
            {
                _cpuCurve = (byte[])cpuCurve.Clone();
                _gpuCurve = (gpuCurve is not null && gpuCurve.Length == 16 && !gpuCurve.All(b => b == 0))
                    ? (byte[])gpuCurve.Clone()
                    : null;

                _hysteresisUp = Math.Clamp(hysteresisUp, 0, 20);
                _hysteresisDown = Math.Clamp(hysteresisDown, 0, 20);

                // Restart the hysteresis state so a new curve takes effect immediately.
                _lastAppliedTemp = -1;
                _pausedUntil = 0;

                if (_timer is null)
                {
                    _timer = new System.Timers.Timer(TICK_MS) { AutoReset = true };
                    _timer.Elapsed += OnTick;
                    _timer.Start();
                    Logger.WriteLine($"UniwillFan: started (up={_hysteresisUp} down={_hysteresisDown})");
                }
                else
                {
                    Logger.WriteLine($"UniwillFan: curve updated (up={_hysteresisUp} down={_hysteresisDown})");
                }

                _ownershipLogged = false;
            }

            // Apply one value right away instead of waiting for the first tick.
            Apply();
            return true;
        }

        /// <summary>Stop driving the fans and hand control back to the EC.</summary>
        public static void Stop(bool log = true)
        {
            lock (_lock)
            {
                if (_timer is not null)
                {
                    _timer.Stop();
                    _timer.Elapsed -= OnTick;
                    _timer.Dispose();
                    _timer = null;
                    _boost = false;
                    _pausedUntil = 0;
                    if (!SetBoost(false)) Logger.WriteLine("UniwillFan: could not clear boost");
                    if (log) Logger.WriteLine("UniwillFan: stopped, EC regains control");
                }

                _cpuCurve = null;
                _gpuCurve = null;
                _lastPwm = -1;
                _lastAppliedTemp = -1;
                _consecutiveFailures = 0;
                _hotTicks = 0;
                _hot = false;
            }
        }

        /// <summary>
        /// Re-assert control after a power event. The EC forgets both the fan PWM and
        /// the charge gate on resume, so both have to be re-pushed. Safe to call when
        /// the engine is not running.
        /// </summary>
        public static void Refresh()
        {
            lock (_lock)
            {
                if (_timer is null || _cpuCurve is null) return;
            }

            // Force a full re-push: the cached PWM is meaningless after an EC reset.
            _lastPwm = -1;
            _lastAppliedTemp = -1;
            _ownershipLogged = false;
            _consecutiveFailures = 0;
            _pausedUntil = 0;

            Apply();
        }

        private static void OnTick(object? sender, ElapsedEventArgs e)
        {
            Apply();
        }

        private static void Apply()
        {
            byte[]? curve;
            int hysteresisUp, hysteresisDown;

            lock (_lock)
            {
                if (_timer is null || _cpuCurve is null) return;
                if (Environment.TickCount64 < _pausedUntil) return;
                curve = _cpuCurve;
                hysteresisUp = _hysteresisUp;
                hysteresisDown = _hysteresisDown;
            }

            int cpuTemp = UniwillEC.Read(UniwillReg.CPU_TEMP);
            int gpuTemp = UniwillEC.Read(UniwillReg.GPU_TEMP);

            // Only one PWM value reaches the fans on this chassis (see UniwillReg), so a
            // single curve has to answer for both dies. Driving it from the CPU sensor
            // alone would leave the fans idling during a GPU-bound load while the
            // graphics die cooks, so the hotter of the two wins.
            int temp = cpuTemp;
            bool gpuValid = gpuTemp > 0 && gpuTemp <= 125;

            if (gpuValid && gpuTemp > temp) temp = gpuTemp;

            if (temp <= 0 || temp > 125)
            {
                // Sensor glitch: keep the previous duty rather than guessing.
                return;
            }

            // Safety: if the EC reports a fan fault, stop interfering entirely so the
            // firmware's own protection logic has full control.
            int apOem = UniwillEC.Read(UniwillReg.AP_OEM);
            if (apOem >= 0 && (apOem & UniwillReg.AP_OEM_FAN_ABNORMAL) != 0)
            {
                Logger.WriteLine("UniwillFan: EC reports FAN_ABNORMAL, releasing control");
                Stop();
                return;
            }

            int duty = EvaluateCurve(curve, temp, hysteresisUp, hysteresisDown);
            if (IsOverheated(temp)) duty = 100;
            int pwm = Math.Clamp(duty * UniwillReg.PWM_MAX / 100, PWM_FLOOR, UniwillReg.PWM_MAX);

            lock (_lock) Push(temp, duty, pwm);
        }

        private static bool IsOverheated(int temp)
        {
            lock (_lock)
            {
                _hotTicks = temp >= HOT_ON ? _hotTicks + 1 : 0;

                if (!_hot && _hotTicks >= HOT_TICKS)
                {
                    _hot = true;
                    Logger.WriteLine($"UniwillFan: {temp}C, full speed until {HOT_OFF}C");
                }
                else if (_hot && temp <= HOT_OFF)
                {
                    _hot = false;
                    Logger.WriteLine($"UniwillFan: {temp}C, back to the curve");
                }

                return _hot;
            }
        }

        private static void Push(int temp, int duty, int pwm)
        {
            // Stop or Pause may have run since the curve was read; never turn boost back on.
            if (_timer is null || Environment.TickCount64 < _pausedUntil) return;

            if (pwm != _lastPwm)
            {
                if (!_ownershipLogged)
                {
                    Logger.WriteLine($"UniwillFan: driving fans, {temp}C -> {duty}% ({pwm}/{UniwillReg.PWM_MAX})");
                    _ownershipLogged = true;
                }
                _lastPwm = pwm;
            }
            // Note: the write below is repeated every tick even when the value is
            // unchanged, because the EC reverts it if we stay silent.

            // Without a watchdog boost stays off, and the EC may ignore the curve when cool.
            if (UniwillFanGuard.Beat())
            {
                if (_boost && Environment.TickCount64 >= _boostRenewAt)
                {
                    SetBoost(false);
                    _boost = false;
                    Thread.Sleep(1);
                }
                if (!_boost) _boostRenewAt = Environment.TickCount64 + BOOST_RENEW_MS;
                _boost = true;
                SetBoost(true);
            }
            else if (_boost)
            {
                SetBoost(false);
                _boost = false;
            }

            // The writable PWM lives above the direct window and needs the mailbox.
            bool ok1 = UniwillMailbox.Write(UniwillReg.PWM_1_WRITABLE, pwm);
            bool ok2 = UniwillMailbox.Write(UniwillReg.PWM_2_WRITABLE, pwm);

            if (!ok1 && !ok2)
            {
                _consecutiveFailures++;

                // A single transient failure must not kill fan control; the EC is still
                // running its own curve at this point, so staying silent is safe.
                if (_consecutiveFailures >= MAX_FAILURES)
                {
                    Logger.WriteLine($"UniwillFan: {_consecutiveFailures} consecutive mailbox failures, releasing control");
                    Stop();
                }
            }
            else
            {
                _consecutiveFailures = 0;
            }
        }

        /// <summary>
        /// Evaluate a 16-byte G-Helper curve with hysteresis.
        ///
        /// Hysteresis is applied in software because the Uniwill EC has no equivalent
        /// register. Fan speed is allowed to rise immediately but only falls once the
        /// temperature has dropped by the "down" margin, which prevents audible
        /// hunting around a threshold.
        /// </summary>
        public static int EvaluateCurve(byte[] curve, int temp, int hysteresisUp, int hysteresisDown)
        {
            int heldTemp;

            lock (_lock)
            {
                if (_lastAppliedTemp < 0)
                {
                    _lastAppliedTemp = temp;
                    heldTemp = temp;
                }
                else if (temp > _lastAppliedTemp)
                {
                    // Only accept an upward move once it clears the up-margin.
                    if (temp - _lastAppliedTemp >= Math.Max(1, hysteresisUp))
                        _lastAppliedTemp = temp;
                    heldTemp = _lastAppliedTemp;
                }
                else if (temp < _lastAppliedTemp)
                {
                    // Only accept a downward move once it clears the down-margin.
                    if (_lastAppliedTemp - temp >= Math.Max(1, hysteresisDown))
                        _lastAppliedTemp = temp;
                    heldTemp = _lastAppliedTemp;
                }
                else
                {
                    heldTemp = temp;
                }
            }

            return Interpolate(curve, heldTemp);
        }

        private static int Interpolate(byte[] curve, int temp)
        {
            int[] temps = new int[8];
            int[] duties = new int[8];

            for (int i = 0; i < 8; i++)
            {
                temps[i] = curve[i];
                duties[i] = curve[i + 8];
            }

            if (temp <= temps[0]) return duties[0];
            if (temp >= temps[7]) return duties[7];

            for (int i = 0; i < 7; i++)
            {
                if (temp >= temps[i] && temp <= temps[i + 1])
                {
                    int span = temps[i + 1] - temps[i];
                    if (span <= 0) return duties[i + 1];

                    double ratio = (double)(temp - temps[i]) / span;
                    double value = duties[i] + ratio * (duties[i + 1] - duties[i]);
                    return (int)Math.Round(Math.Clamp(value, 0, 100));
                }
            }

            return duties[7];
        }
    }
}
