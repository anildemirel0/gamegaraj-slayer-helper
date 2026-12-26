using GHelper.USB;
using System.Drawing;

namespace GHelper.Uniwill
{
    /// <summary>
    /// Keyboard backlight control for Uniwill EC based laptops.
    ///
    /// These machines have no ASUS Aura HID device, so the whole Aura stack is a
    /// dead end here. The EC does expose the same panel directly:
    ///
    ///   0x0769 / 0x076A / 0x076B  red / green / blue intensity, 0..50
    ///   0x0767 bit5               RGB_APPLY_COLOR - commits the colour
    ///   0x078C bits7:5            brightness level 0..4
    ///   0x078C bit4               KBD_APPLY - commits the brightness
    ///   0x078C bit1               KBD_POWER_OFF
    ///
    /// Verified on a Slayer X7T-5060: writing the three channels followed by
    /// RGB_APPLY_COLOR changes the keyboard colour, and the brightness field works
    /// with the levels 0..4 used by the EC.
    ///
    /// Note: an RGB value of exactly 0,0,0 makes the EC restore its own default
    /// colour, so a black request is written as 1,1,1 (faint white) - the same
    /// workaround the Linux driver uses.
    /// </summary>
    internal static class UniwillKeyboard
    {
        /// <summary>True when the EC reports a keyboard backlight it can drive.</summary>
        public static bool IsSupported
        {
            get
            {
                if (!AppConfig.IsUniwill()) return false;
                if (!UniwillEC.IsConnected) return false;

                int status = UniwillEC.Read(UniwillReg.KBD_STATUS);
                return status >= 0;
            }
        }

        /// <summary>Hardware brightness level, 0..4.</summary>
        public static int GetBrightness()
        {
            int status = UniwillEC.Read(UniwillReg.KBD_STATUS);
            if (status < 0) return -1;

            if ((status & UniwillReg.KBD_POWER_OFF) != 0) return 0;

            return (status & UniwillReg.KBD_BRIGHTNESS_MASK) >> UniwillReg.KBD_BRIGHTNESS_SHIFT;
        }

        /// <summary>
        /// Set the hardware brightness level (0..4). G-Helper uses 0..3, so the
        /// caller scales; level 0 turns the panel off.
        /// </summary>
        public static bool SetBrightness(int level)
        {
            if (!IsSupported) return false;

            int status = UniwillEC.Read(UniwillReg.KBD_STATUS);
            if (status < 0) return false;

            level = Math.Clamp(level, 0, 4);

            int cleared = status & ~(UniwillReg.KBD_BRIGHTNESS_MASK
                                     | UniwillReg.KBD_APPLY
                                     | UniwillReg.KBD_POWER_OFF);

            int updated = cleared | (level << UniwillReg.KBD_BRIGHTNESS_SHIFT);

            if (level == 0) updated |= UniwillReg.KBD_POWER_OFF;
            else updated |= UniwillReg.KBD_APPLY;

            if (!UniwillEC.Write(UniwillReg.KBD_STATUS, updated)) return false;

            Logger.WriteLine($"UniwillKeyboard: brightness {level} (status 0x{status:X2} -> 0x{updated:X2})");
            return true;
        }

        /// <summary>
        /// The Fn backlight keys are handled by the EC alone. Store the level they set, or
        /// G-Helper would bring back its own on the next start, wake or unlock.
        /// </summary>
        public static void SyncFromHardware()
        {
            Thread.Sleep(100); // let the EC finish its own update

            int status = UniwillEC.Read(UniwillReg.KBD_STATUS);
            if (status < 0) return;

            int level = (status & UniwillReg.KBD_BRIGHTNESS_MASK) >> UniwillReg.KBD_BRIGHTNESS_SHIFT;

            // We switch the panel off with KBD_POWER_OFF; the keys only change the level.
            if (level > 0 && (status & UniwillReg.KBD_POWER_OFF) != 0) SetBrightness(level);

            // Hardware 0..4 to the 0..3 used by the app, the inverse of Aura.DirectBrightness.
            int brightness = level >= 4 ? 3 : Math.Min(level, 2);
            AppConfig.Set("keyboard_brightness", brightness);
            AppConfig.Set("keyboard_brightness_ac", brightness);
            Logger.WriteLine($"UniwillKeyboard: Fn key, level {level} (status 0x{status:X2}) saved as {brightness}");

            Program.settingsForm?.BeginInvoke(() =>
            {
                var extra = Program.settingsForm.extraForm;
                if (extra != null && extra.Text != "") extra.VisualiseBacklight(brightness);
            });
        }

        /// <summary>
        /// Push a solid colour to the keyboard. Intensities are 0..255 and are
        /// scaled to the 0..50 range the EC expects.
        /// </summary>
        public static bool SetColor(Color color)
        {
            if (!IsSupported) return false;

            int r = ScaleChannel(color.R);
            int g = ScaleChannel(color.G);
            int b = ScaleChannel(color.B);

            // 0,0,0 is special-cased by the EC into "restore the default colour".
            if (r == 0 && g == 0 && b == 0)
            {
                r = g = b = 1;
            }

            if (!UniwillEC.Write(UniwillReg.KBD_RGB_RED, r)) return false;
            if (!UniwillEC.Write(UniwillReg.KBD_RGB_GREEN, g)) return false;
            if (!UniwillEC.Write(UniwillReg.KBD_RGB_BLUE, b)) return false;

            ApplyColor();
            return true;
        }

        /// <summary>Commit whatever is currently in the colour registers.</summary>
        public static void ApplyColor()
        {
            int trigger = UniwillEC.Read(UniwillReg.TRIGGER);
            if (trigger < 0) return;

            UniwillEC.Write(UniwillReg.TRIGGER, trigger | UniwillReg.TRIGGER_RGB_APPLY_COLOR);
        }

        /// <summary>Read back the three colour channels, as seen by the EC.</summary>
        public static Color? GetColor()
        {
            int r = UniwillEC.Read(UniwillReg.KBD_RGB_RED);
            int g = UniwillEC.Read(UniwillReg.KBD_RGB_GREEN);
            int b = UniwillEC.Read(UniwillReg.KBD_RGB_BLUE);

            if (r < 0 || g < 0 || b < 0) return null;

            return Color.FromArgb(UnscaleChannel(r), UnscaleChannel(g), UnscaleChannel(b));
        }

        private static int ScaleChannel(byte value) =>
            Math.Clamp((int)Math.Round(value * UniwillReg.KBD_LED_MAX_INTENSITY / 255.0), 0,
                UniwillReg.KBD_LED_MAX_INTENSITY);

        private static int UnscaleChannel(int value) =>
            Math.Clamp((int)Math.Round(value * 255.0 / UniwillReg.KBD_LED_MAX_INTENSITY), 0, 255);
    }
}
