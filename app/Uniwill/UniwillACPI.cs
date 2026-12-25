using GHelper.Uniwill;

namespace GHelper.Uniwill
{
    /// <summary>
    /// Adapts the ASUS ATKACPI device-ID surface onto the Uniwill EC register set.
    ///
    /// G-Helper addresses hardware through ~100 call sites of
    /// <c>Program.acpi.DeviceGet(id)</c> / <c>DeviceSet(id, value)</c> using the ASUS
    /// "device" identifiers (0x00120094, 0x00110024, ...). Rather than rewrite every
    /// caller, <see cref="AsusACPI"/> forwards to this class when the machine is a
    /// Uniwill platform, and the mapping below turns each ASUS identifier into the
    /// equivalent EC operation.
    ///
    /// Contract that callers rely on and that must be preserved:
    ///
    ///   * DeviceGet returns a value &gt;= 0 for anything supported, and a negative
    ///     value for anything unsupported. AsusACPI.IsSupported() is literally
    ///     "DeviceGet(id) >= 0", so getting this wrong disables whole features.
    ///   * DeviceSet returns 1 on success.
    /// </summary>
    public static class UniwillACPI
    {
        /// <summary>
        /// GET counterpart. Returns null when the identifier has no Uniwill meaning,
        /// which the caller translates into the "unsupported" negative result.
        /// </summary>
        public static int? Get(uint deviceId)
        {
            // GPUEco is a computed property (differs per platform), so it cannot be
            // used as a switch label. Resolve it up front.
            uint gpuEco = AsusACPI.GPUEco;

            if (deviceId == AsusACPI.Temp_CPU)
            {
                int t = UniwillEC.Read(UniwillReg.CPU_TEMP);
                return t >= 0 ? t : null;
            }

            if (deviceId == AsusACPI.Temp_GPU)
            {
                int t = UniwillEC.Read(UniwillReg.GPU_TEMP);
                return t >= 0 ? t : null;
            }

            if (deviceId == AsusACPI.CPU_Fan)
            {
                int rpm = UniwillEC.ReadWordBE(UniwillReg.MAIN_FAN_RPM);
                // G-Helper renders this as "rpm * 100" and expects the ASUS scale,
                // where the ACPI value is hundreds of RPM. Report hundreds so the
                // existing UI code keeps working without a special case.
                return rpm >= 0 ? (rpm + 50) / 100 : null;
            }

            if (deviceId == AsusACPI.GPU_Fan)
            {
                int rpm = UniwillEC.ReadWordBE(UniwillReg.SECOND_FAN_RPM);
                return rpm >= 0 ? (rpm + 50) / 100 : null;
            }

            if (deviceId == AsusACPI.BatteryLimit)
                return UniwillCharge.GetLimit();

            if (deviceId == gpuEco)
                return GHelper.Gpu.GPUModeControl.IsUniwillGpuDisabled() ? 1 : 0;

            if (deviceId == AsusACPI.GPUXGConnected)
                return 0;

            if (deviceId == AsusACPI.StatusMode || deviceId == AsusACPI.PerformanceMode)
                return AppConfig.Get("performance_mode");

            if (deviceId == AsusACPI.FanHysteresis)
            {
                var (up, down) = GetHysteresis();
                return (down << 8) | up;
            }

            return null;
        }

        /// <summary>
        /// SET counterpart. Returns null when the identifier is not handled here, so
        /// the caller can fall through to its normal (failing) ASUS path.
        /// </summary>
        public static int? Set(uint deviceId, int value)
        {
            switch (deviceId)
            {
                case AsusACPI.BatteryLimit:
                    return UniwillCharge.SetLimit(value) ? 1 : 0;

                case AsusACPI.PerformanceMode:
                case AsusACPI.StatusMode:
                    return SetPerformanceMode(value);

                default:
                    return null;
            }
        }

        private static (int up, int down) GetHysteresis()
        {
            // AppConfig returns -1 for an unset mode, so fall back to a sane default
            // instead of letting a negative value reach the curve engine.
            int up = AppConfig.GetMode("hysteresis_up");
            int down = AppConfig.GetMode("hysteresis_down");

            if (up <= 0) up = 3;
            if (down <= 0) down = 3;

            return (up, down);
        }

        private static int SetPerformanceMode(int mode)
        {
            // A performance mode has no single EC register on Uniwill: it is a
            // combination of the fan curve (owned by UniwillFan), the Windows power
            // overlay (owned by PowerNative) and the GPU power target. The caller
            // still orchestrates those; we only record the intent here so that
            // DeviceGet(PerformanceMode) round-trips.
            AppConfig.Set("performance_mode", mode);
            Logger.WriteLine($"UniwillACPI: performance mode {mode}");
            return 1;
        }

        /// <summary>
        /// Handles the full-payload SET variant. Only the fan curve identifiers matter
        /// because they carry 16 bytes rather than a single integer.
        /// </summary>
        public static int? Set(uint deviceId, byte[] payload)
        {
            switch (deviceId)
            {
                case AsusACPI.DevsCPUFanCurve:
                {
                    if (payload.Length < 16) return 0;

                    var (up, down) = GetHysteresis();

                    // The GPU curve is not independent on this chassis, so pass null and
                    // let the CPU curve drive both PWM channels.
                    bool ok = UniwillFan.Start(payload, null, up, down);
                    return ok ? 1 : 0;
                }

                case AsusACPI.DevsGPUFanCurve:
                {
                    // GPU curve on its own does not start the engine: it is merged into
                    // the CPU curve write which always precedes it in AutoFans().
                    return UniwillFan.IsRunning ? 1 : 0;
                }

                case AsusACPI.DevsMidFanCurve:
                    return 0;

                case AsusACPI.DevsCPUFan:
                case AsusACPI.DevsGPUFan:
                    // Fan range (min/max duty) has no EC equivalent; acknowledge so the
                    // caller does not fall back to resetting the performance mode.
                    return UniwillFan.IsRunning ? 1 : 0;

                case AsusACPI.FanHysteresis:
                    return 1;

                default:
                    return null;
            }
        }

        /// <summary>
        /// Build a G-Helper 16-byte curve from the OEM table stored in the EC.
        ///
        /// The EC keeps 10 usable points per fan, in three parallel tables:
        ///   temp start / temp end  - hysteresis band per step
        ///   fan speed              - duty, scaled 0..200 on this firmware
        /// G-Helper works with 8 points, so the table is resampled evenly.
        ///
        /// Verified values on a Slayer X7T-5060 (matches the OEM default profile):
        ///   CPU: 48,52,56,60,64,68,72,76,80,85 C  ->  0,60,70,80,100,110,120,140,160,180
        /// </summary>
        private static byte[]? ReadEcCurve(AsusFan device)
        {
            uint tempStart = device == AsusFan.GPU
                ? UniwillReg.GPU_TEMP_START_TABLE
                : UniwillReg.CPU_TEMP_START_TABLE;

            uint tempEnd = device == AsusFan.GPU
                ? UniwillReg.GPU_TEMP_END_TABLE
                : UniwillReg.CPU_TEMP_END_TABLE;

            uint dutyTable = device == AsusFan.GPU
                ? UniwillReg.GPU_FAN_SPEED_TABLE
                : UniwillReg.CPU_FAN_SPEED_TABLE;

            // 0xFF pads the unused slots, so the real length is counted, not assumed.
            var temps = new List<int>();
            var duties = new List<int>();

            for (uint i = 0; i < UniwillReg.FAN_TABLE_POINTS; i++)
            {
                int temp = UniwillEC.Read(tempEnd + i);
                int duty = UniwillEC.Read(dutyTable + i);

                if (temp < 0 || duty < 0) return null;
                if (temp == 0xFF || temp < 20 || temp > 120) break;

                temps.Add(temp);
                duties.Add(duty);
            }

            if (temps.Count < 4) return null;

            byte[] curve = new byte[16];
            int last = temps.Count - 1;

            for (int i = 0; i < 8; i++)
            {
                // Spread the 8 G-Helper points across the OEM table, keeping both ends.
                double pos = (double)i * last / 7;
                int lo = (int)Math.Floor(pos);
                int hi = Math.Min(last, lo + 1);
                double frac = pos - lo;

                double temp = temps[lo] + frac * (temps[hi] - temps[lo]);
                double duty = duties[lo] + frac * (duties[hi] - duties[lo]);

                curve[i] = (byte)Math.Clamp((int)Math.Round(temp), 0, 255);

                // EC duty tops out at 100% = PWM_MAX on this firmware (200), so scale
                // against that rather than the 0..255 hardware width. Using 255 here
                // makes every point read ~20% low and the curve looks far too weak.
                int percent = (int)Math.Round(duty * 100.0 / UniwillReg.PWM_MAX);
                curve[i + 8] = (byte)Math.Clamp(percent, 0, 100);
            }

            // G-Helper draws these as a line chart; strictly increasing X keeps it sane.
            for (int i = 1; i < 8; i++)
                if (curve[i] <= curve[i - 1]) curve[i] = (byte)(curve[i - 1] + 1);

            return curve;
        }

        /// <summary>GET variant for identifiers that return a buffer.</summary>
        public static byte[]? GetBuffer(uint deviceId, int mode)
        {
            if (deviceId == AsusACPI.DevsCPUFanCurve || deviceId == AsusACPI.DevsGPUFanCurve)
            {
                AsusFan fan = deviceId == AsusACPI.DevsGPUFanCurve ? AsusFan.GPU : AsusFan.CPU;

                // Prefer the curve actually programmed into the EC. That is what the
                // "Reset" button in the fans window should restore, instead of one of
                // G-Helper's hard-coded ASUS profiles.
                byte[]? ecCurve = ReadEcCurve(fan);
                if (ecCurve is not null) return ecCurve;

                byte[] curve = AppConfig.GetFanConfig(fan);
                if (curve is null || curve.Length != 16 || curve.All(b => b == 0)) return null;

                return curve;
            }

            return null;
        }

        /// <summary>Identifiers that this backend deliberately does not support.</summary>
        public static bool IsUnsupported(uint deviceId)
        {
            // Note: GPUEco / GPUMux are computed properties (they differ per platform),
            // so resolve them before comparing.
            uint gpuMux = AsusACPI.GPUMux;

            if (deviceId == gpuMux) return true;

            return deviceId switch
            {
                AsusACPI.Mid_Fan => true,
                AsusACPI.DevsMidFanCurve => true,
                AsusACPI.DevsMidFanFloor => true,
                AsusACPI.GPUXG => true,
                AsusACPI.ScreenOverdrive => true,
                AsusACPI.ScreenOverdriveSupport => true,
                AsusACPI.ScreenMiniled1 => true,
                AsusACPI.ScreenMiniled2 => true,
                AsusACPI.TUF_KB => true,
                AsusACPI.TUF_KB2 => true,
                AsusACPI.TUF_KB_STATE => true,
                AsusACPI.TUF_KB_BRIGHTNESS => true,
                _ => false
            };
        }
    }
}
