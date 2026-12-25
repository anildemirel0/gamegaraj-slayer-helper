using GHelper.Uniwill;

namespace GHelper.Uniwill
{
    /// <summary>
    /// Battery charge limit for Uniwill EC laptops.
    ///
    /// The EC keeps the limit in 0x07B9 (bits 6:0, bit 7 = "limit reached"). On this
    /// firmware writing that register alone does nothing: the charge control loop in
    /// the EC is gated behind <c>xram[0x07C3] == 4</c> (or a ROMID matching one of the
    /// enabled product lines). The gate is a product-line authorisation byte.
    ///
    /// Verified on a Slayer X7T-5060 (firmware N.1.21GAR00):
    ///
    ///   * 0x07B9 = 60 alone, 60 s       -> no effect
    ///   * 0x087F = 60 + 0x07B9 = 60     -> no effect
    ///   * 0x07B9 = 60 + 0x07C3 = 4      -> active within 6 s, 0x07B9 reads 0xBC
    ///   * 0x07C3 = 0                    -> control released again
    ///
    /// So the gate byte is both necessary and sufficient here. It is volatile, which
    /// means it must be re-asserted after every boot and resume - that is what
    /// <see cref="Reapply"/> is for.
    ///
    /// We deliberately never touch the ROMID block (0x0770..): that is the product
    /// identity and changing it sends the EC down other product-line code paths.
    /// </summary>
    public static class UniwillCharge
    {
        public const int MinLimit = 40;
        public const int MaxLimit = 100;

        /// <summary>Read the active charge limit. 100 means "no limit".</summary>
        public static int GetLimit()
        {
            int raw = UniwillEC.Read(UniwillReg.CHARGE_CTRL);
            if (raw < 0) return -1;

            int value = raw & UniwillReg.CHARGE_CTRL_MASK;
            return value == 0 ? 100 : Math.Min(value, 100);
        }

        /// <summary>True when the EC reports it has reached the configured limit.</summary>
        public static bool IsLimitReached()
        {
            int raw = UniwillEC.Read(UniwillReg.CHARGE_CTRL);
            return raw >= 0 && (raw & UniwillReg.CHARGE_CTRL_REACHED) != 0;
        }

        /// <summary>True when the charge gate is currently open, i.e. the limit is enforced.</summary>
        public static bool IsGateOpen()
        {
            int gate = UniwillEC.Read(UniwillReg.CHARGE_GATE);
            return gate == UniwillReg.CHARGE_GATE_OPEN;
        }

        /// <summary>
        /// Apply a charge limit. A value of 100 (or out of range) releases the limit.
        /// </summary>
        public static bool SetLimit(int limit)
        {
            if (limit >= MaxLimit)
            {
                Release();
                return true;
            }

            limit = Math.Clamp(limit, MinLimit, MaxLimit - 1);

            // Order matters: the threshold first, then the gate. Opening the gate with
            // a stale threshold would briefly apply whatever was stored from last time.
            bool wroteLimit = UniwillEC.Write(UniwillReg.CHARGE_CTRL, limit);
            bool wroteGate = UniwillEC.Write(UniwillReg.CHARGE_GATE, UniwillReg.CHARGE_GATE_OPEN);

            Logger.WriteLine($"UniwillCharge: limit {limit}% (limit={wroteLimit} gate={wroteGate})");

            // Best effort persistence: the mailbox can store the value for the firmware,
            // but on this build the gate is still required on every boot. Failure here
            // is not fatal because Reapply() writes both registers anyway.
            if (UniwillMailbox.IsAvailable)
                UniwillMailbox.Write(UniwillReg.CHARGE_STORED, limit);

            return wroteLimit && wroteGate;
        }

        /// <summary>Remove the charge limit and hand charging back to the EC.</summary>
        public static void Release()
        {
            UniwillEC.Write(UniwillReg.CHARGE_CTRL, 0);
            UniwillEC.Write(UniwillReg.CHARGE_GATE, 0);

            if (UniwillMailbox.IsAvailable)
                UniwillMailbox.Write(UniwillReg.CHARGE_STORED, 0);

            Logger.WriteLine("UniwillCharge: limit released");
        }

        /// <summary>
        /// Re-assert the stored limit. Must be called after boot, after resume and
        /// whenever the charge gate may have been reset by the EC.
        /// </summary>
        public static void Reapply()
        {
            int limit = AppConfig.Get("charge_limit");
            if (limit <= 0 || limit >= MaxLimit)
            {
                Release();
                return;
            }

            SetLimit(limit);
        }

        /// <summary>
        /// Read the OEM charging profile (bits 5:4 of 0x07A6).
        /// 0 = high capacity / 100%, 1 = balanced, 2 = stationary.
        /// </summary>
        public static int GetProfile()
        {
            int raw = UniwillEC.Read(UniwillReg.OEM_4);
            if (raw < 0) return -1;
            return (raw & UniwillReg.CHARGING_PROFILE_MASK) >> UniwillReg.CHARGING_PROFILE_SHIFT;
        }

        public static bool SetProfile(int profile)
        {
            if (profile < 0 || profile > 2) return false;

            int raw = UniwillEC.Read(UniwillReg.OEM_4);
            if (raw < 0) return false;

            int value = (raw & ~UniwillReg.CHARGING_PROFILE_MASK)
                        | ((profile << UniwillReg.CHARGING_PROFILE_SHIFT) & UniwillReg.CHARGING_PROFILE_MASK);

            bool ok = UniwillEC.Write(UniwillReg.OEM_4, value);
            if (ok) Logger.WriteLine($"UniwillCharge: profile {profile}");

            return ok;
        }
    }
}
