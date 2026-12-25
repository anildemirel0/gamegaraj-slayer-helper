namespace GHelper.Uniwill
{
    /// <summary>
    /// Uniwill / Tongfang EC register map.
    ///
    /// Reference: Linux kernel drivers/platform/x86/uniwill/uniwill-acpi.c (GPL-2.0)
    /// plus live verification on a GameGaraj Slayer X7T-5060 (i7-14650HX + RTX 5060,
    /// BIOS N.1.21GAR00). Values marked "verified" were read back from hardware.
    /// </summary>
    public static class UniwillReg
    {
        // ---- Temperatures (verified: 64 C CPU idle, 32 C GPU idle) ----
        public const uint CPU_TEMP = 0x043E;
        public const uint GPU_TEMP = 0x044F;

        // ---- Fan tachometers, big-endian RPM (verified ~1998 / ~1965) ----
        public const uint MAIN_FAN_RPM = 0x0464;
        public const uint SECOND_FAN_RPM = 0x046C;

        // ---- Identification -------------------------------------------------
        // 0x0740 PROJECT_ID   (verified 0x1A)
        // 0x0741 AP_OEM       bit0 = manual control enabled, bit5 = fan abnormal
        // 0x0742 SUPPORT_5    bit4 = fan turbo supported, bit5 = fan supported
        // 0x0782 BIOS_OEM_2
        public const uint PROJECT_ID = 0x0740;
        public const uint AP_OEM = 0x0741;
        public const uint SUPPORT_5 = 0x0742;
        public const uint BIOS_OEM_2 = 0x0782;

        public const int AP_OEM_MANUAL_CTRL = 1 << 0;
        public const int AP_OEM_FAN_ABNORMAL = 1 << 5;

        public const int SUPPORT_5_FAN_TURBO = 1 << 4;
        public const int SUPPORT_5_FAN = 1 << 5;

        // ---- Manual fan control --------------------------------------------
        // 0x0751 bit7 = USER, bit6 = BOOST, bit5 = HIGH, bit4 = TURBO, bits2:0 = level
        //
        // IMPORTANT: this firmware keeps driving the fans from its own internal curve
        // even when the manual bits are off, and reverts a manual PWM within ~30 s when
        // the writer stops refreshing. We therefore never set the manual bits - that
        // way the EC always recovers on its own if G-Helper dies.
        public const uint MANUAL_FAN_CTRL = 0x0751;

        public const int FAN_MODE_LEVEL_MASK = 0x07;
        public const int FAN_MODE_TURBO = 1 << 4;
        public const int FAN_MODE_HIGH = 1 << 5;
        public const int FAN_MODE_BOOST = 1 << 6;
        public const int FAN_MODE_USER = 1 << 7;

        // ---- Read-only PWM mirrors (EC clamps direct writes, see UniwillFan) ----
        public const uint PWM_1 = 0x075B;
        public const uint PWM_2 = 0x075C;

        // ---- Writable PWM, reachable ONLY through the WMI mailbox ----------
        // Verified: writing 200 here gives ~5500 RPM, 40 gives ~1900 RPM.
        // 0x075B/0x075C are the read-only mirrors of these two.
        public const uint PWM_1_WRITABLE = 0x1804;
        public const uint PWM_2_WRITABLE = 0x1809;

        public const int PWM_MAX = 200;

        // ---- Fan curves stored in EC RAM. Present but IGNORED on this firmware:
        //      writing all 16 slots to 200 did not change fan speed at all.
        public const uint CPU_TEMP_END_TABLE = 0x0F00;
        public const uint CPU_TEMP_START_TABLE = 0x0F10;
        public const uint CPU_FAN_SPEED_TABLE = 0x0F20;

        public const uint GPU_TEMP_END_TABLE = 0x0F30;
        public const uint GPU_TEMP_START_TABLE = 0x0F40;
        public const uint GPU_FAN_SPEED_TABLE = 0x0F50;

        public const int FAN_TABLE_POINTS = 16;

        // ---- Battery / charging --------------------------------------------
        // 0x07B9 bits6:0 = charge limit, bit7 = "limit reached".
        // Writing the limit alone does nothing on this firmware: the EC's charge
        // control loop is gated behind 0x07C3 == 4 (or ROMID[0] == 4/5).
        // Verified: 0x07B9=60 + 0x07C3=4 activates the limit within 6 s; clearing
        // 0x07C3 releases control again.
        public const uint CHARGE_CTRL = 0x07B9;
        public const int CHARGE_CTRL_MASK = 0x7F;
        public const int CHARGE_CTRL_REACHED = 1 << 7;

        public const uint CHARGE_GATE = 0x07C3;
        public const int CHARGE_GATE_OPEN = 4;

        // Persistent copy of the charge limit, only writable through the mailbox.
        // Storing a value here is not enough by itself on this firmware.
        public const uint CHARGE_STORED = 0x087F;

        // 0x07A6 bits5:4 = charging profile (0 = high capacity, 1 = balanced, 2 = stationary)
        public const uint OEM_4 = 0x07A6;
        public const int CHARGING_PROFILE_MASK = 0x30;
        public const int CHARGING_PROFILE_SHIFT = 4;

        // ROMID block start. Product identity - never touch.
        public const uint ROMID_START = 0x0770;

        // ---- GPU power ------------------------------------------------------
        public const uint CTGP_DB_CTRL = 0x0743;
        public const uint CTGP_OFFSET = 0x0744;
        public const uint TPP_OFFSET = 0x0745;
        public const uint DB_OFFSET = 0x0746;

        // ---- Power limits (0 on this model; Intel DTT owns them) ------------
        public const uint PL1 = 0x0783;
        public const uint PL2 = 0x0784;
        public const uint PL4 = 0x0785;

        // ---- Keyboard backlight ---------------------------------------------
        // 0x078C KBD_STATUS  bits7:5 = brightness, bit4 = apply, bit1 = power off,
        //                    bit0 = white-only panel
        // RGB channels live in three consecutive registers right after the status
        // byte. On a white-only panel there is a single brightness value instead.
        public const uint KBD_STATUS = 0x078C;
        public const int KBD_BRIGHTNESS_MASK = 0xE0;
        public const int KBD_BRIGHTNESS_SHIFT = 5;
        public const int KBD_APPLY = 1 << 4;
        public const int KBD_POWER_OFF = 1 << 1;
        public const int KBD_WHITE_ONLY = 1 << 0;

        public const uint KBD_RGB_RED = 0x0769;
        public const uint KBD_RGB_GREEN = 0x076A;
        public const uint KBD_RGB_BLUE = 0x076B;
        public const int KBD_LED_MAX_INTENSITY = 50;

        // ---- Misc ------------------------------------------------------------
        public const uint FN_LOCK = 0x074E;
        public const int FN_LOCK_STATUS = 1 << 4;
        public const uint FN_LOCK_SWITCH = 0x07A4;

        public const uint AC_AUTO_BOOT = 0x0726;

        public const uint TRIGGER = 0x0767;
        public const int TRIGGER_SILENT_MODE = 1 << 3;
        public const int TRIGGER_FAN_BOOST = 1 << 2;
        public const int TRIGGER_RGB_APPLY_COLOR = 1 << 5;
    }
}
