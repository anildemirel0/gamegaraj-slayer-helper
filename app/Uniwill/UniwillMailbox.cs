using System.Management;

namespace GHelper.Uniwill
{
    /// <summary>
    /// Uniwill WMI EC mailbox (root\WMI -> AcpiTest_MULong.GetSetULong).
    ///
    /// This is the OEM's own channel, the same one the GameGaraj control center uses.
    /// It reaches addresses above the direct (H2RAM) window, which is why the writable
    /// fan PWM registers at 0x1804 / 0x1809 are only available here.
    ///
    /// REQUIRES ELEVATION. Verified: a non-elevated process gets "Access denied" when
    /// enumerating the class, while \\\\.\ACPIDriver keeps working. Callers must check
    /// <see cref="IsAvailable"/> and degrade gracefully.
    ///
    /// Payload layout:
    ///   read  : Data = (0x0100 &lt;&lt; 32) | address
    ///   write : Data = (value &lt;&lt; 16) | address
    /// Returns 0xFEFEFEFE on mailbox error.
    /// </summary>
    public static class UniwillMailbox
    {
        private const uint ERROR_SENTINEL = 0xFEFEFEFE;
        private const string WMI_NAMESPACE = @"root\WMI";
        private const string WMI_CLASS = "AcpiTest_MULong";

        private static readonly object _lock = new();
        private static ManagementObject? _instance;
        private static bool? _available;

        /// <summary>
        /// True when the mailbox can be used - i.e. the process is elevated and the
        /// ACPI WMI class is present. Cached; call <see cref="Reset"/> to re-probe.
        /// </summary>
        public static bool IsAvailable
        {
            get
            {
                lock (_lock)
                {
                    if (_available is not null) return (bool)_available;
                    _available = Probe();
                    return (bool)_available;
                }
            }
        }

        private static bool Probe()
        {
            if (!GHelper.Helpers.ProcessHelper.IsUserAdministrator())
            {
                Logger.WriteLine("UniwillMailbox: not elevated, mailbox unavailable");
                return false;
            }

            try
            {
                using var searcher = new ManagementObjectSearcher(
                    WMI_NAMESPACE, $"SELECT * FROM {WMI_CLASS}");

                foreach (ManagementObject obj in searcher.Get())
                {
                    _instance = obj;
                    break;
                }

                if (_instance is null)
                {
                    Logger.WriteLine("UniwillMailbox: no " + WMI_CLASS + " instance");
                    return false;
                }

                // Sanity read of the project ID; a live EC answers with a small value.
                uint probe = Invoke(0x0100UL << 32 | UniwillReg.PROJECT_ID);
                if (probe == ERROR_SENTINEL)
                {
                    Logger.WriteLine("UniwillMailbox: mailbox error sentinel on probe");
                    return false;
                }

                Logger.WriteLine($"UniwillMailbox: available (project 0x{probe & 0xFF:X2})");
                return true;
            }
            catch (Exception ex)
            {
                Logger.WriteLine("UniwillMailbox probe: " + ex.Message);
                return false;
            }
        }

        /// <summary>Read one EC register through the mailbox. Returns -1 on failure.</summary>
        public static int Read(uint address)
        {
            if (!IsAvailable) return -1;

            lock (_lock)
            {
                uint result = Invoke(0x0100UL << 32 | address);
                if (result == ERROR_SENTINEL) return -1;
                return (int)(result & 0xFF);
            }
        }

        /// <summary>Write one EC register through the mailbox. Returns true on success.</summary>
        public static bool Write(uint address, int value)
        {
            if (!IsAvailable) return false;

            lock (_lock)
            {
                uint result = Invoke((ulong)(uint)value << 16 | address);
                if (result == ERROR_SENTINEL) return false;
                return true;
            }
        }

        private static uint Invoke(ulong data)
        {
            if (_instance is null) return ERROR_SENTINEL;

            try
            {
                using var inParams = _instance.GetMethodParameters("GetSetULong");
                inParams["Data"] = data;
                using var outParams = _instance.InvokeMethod("GetSetULong", inParams, null);
                if (outParams is null) return ERROR_SENTINEL;
                return Convert.ToUInt32(outParams["Return"]);
            }
            catch (Exception ex)
            {
                Logger.WriteLine("UniwillMailbox invoke: " + ex.Message);
                return ERROR_SENTINEL;
            }
        }

        public static void Reset()
        {
            lock (_lock)
            {
                _instance?.Dispose();
                _instance = null;
                _available = null;
            }
        }
    }
}
