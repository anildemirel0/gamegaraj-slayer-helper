using System.Runtime.InteropServices;

namespace GHelper.Uniwill
{
    /// <summary>
    /// Direct EC access on Uniwill / Tongfang laptops through the OEM-supplied
    /// UWACPIDriver.sys device (\\\\.\\ACPIDriver, bound to ACPI\INOU0000).
    ///
    /// Read  : IOCTL 0x9C40A488, input = uint32 address,        output = 8 bytes, value in byte 0
    /// Write : IOCTL 0x9C40A48C, input = uint32 address + uint32 value, output = 8 bytes
    ///
    /// These writes need no elevation, unlike the WMI mailbox (see UniwillMailbox).
    /// All EC RAM is volatile: values are lost on power loss / EC reset.
    /// </summary>
    public static class UniwillEC
    {
        private const string FILE_NAME = @"\\.\ACPIDriver";
        private const uint IOCTL_EC_READ = 0x9C40A488;
        private const uint IOCTL_EC_WRITE = 0x9C40A48C;

        private const uint GENERIC_READ = 0x80000000;
        private const uint GENERIC_WRITE = 0x40000000;
        private const uint FILE_SHARE_READ = 1;
        private const uint FILE_SHARE_WRITE = 2;
        private const uint OPEN_EXISTING = 3;
        private const uint FILE_ATTRIBUTE_NORMAL = 0x80;

        [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
        private static extern IntPtr CreateFile(
            string lpFileName,
            uint dwDesiredAccess,
            uint dwShareMode,
            IntPtr lpSecurityAttributes,
            uint dwCreationDisposition,
            uint dwFlagsAndAttributes,
            IntPtr hTemplateFile);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool DeviceIoControl(
            IntPtr hDevice,
            uint dwIoControlCode,
            byte[] lpInBuffer,
            uint nInBufferSize,
            byte[] lpOutBuffer,
            uint nOutBufferSize,
            ref uint lpBytesReturned,
            IntPtr lpOverlapped);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool CloseHandle(IntPtr hObject);

        private static readonly object _lock = new();
        private static IntPtr _handle = new(-1);
        private static bool _tried;

        public static bool IsConnected
        {
            get
            {
                lock (_lock)
                {
                    EnsureOpen();
                    return _handle != new IntPtr(-1);
                }
            }
        }

        private static void EnsureOpen()
        {
            if (_tried && _handle != new IntPtr(-1)) return;
            _tried = true;

            if (_handle != new IntPtr(-1)) return;

            try
            {
                _handle = CreateFile(
                    FILE_NAME,
                    GENERIC_READ | GENERIC_WRITE,
                    FILE_SHARE_READ | FILE_SHARE_WRITE,
                    IntPtr.Zero,
                    OPEN_EXISTING,
                    FILE_ATTRIBUTE_NORMAL,
                    IntPtr.Zero);

                if (_handle == new IntPtr(-1))
                {
                    Logger.WriteLine($"UniwillEC: can't open {FILE_NAME} (err {Marshal.GetLastWin32Error()})");
                }
                else
                {
                    Logger.WriteLine($"UniwillEC: connected to {FILE_NAME}");
                }
            }
            catch (Exception ex)
            {
                Logger.WriteLine("UniwillEC open: " + ex.Message);
                _handle = new IntPtr(-1);
            }
        }

        /// <summary>Read one EC register. Returns -1 on failure.</summary>
        public static int Read(uint address)
        {
            lock (_lock)
            {
                EnsureOpen();
                if (_handle == new IntPtr(-1)) return -1;

                try
                {
                    byte[] input = BitConverter.GetBytes(address);
                    byte[] output = new byte[8];
                    uint returned = 0;

                    if (!DeviceIoControl(_handle, IOCTL_EC_READ, input, 4, output, 8, ref returned, IntPtr.Zero))
                        return -1;

                    return output[0];
                }
                catch (Exception ex)
                {
                    Logger.WriteLine("UniwillEC read: " + ex.Message);
                    return -1;
                }
            }
        }

        /// <summary>Write one EC register. Returns true on success.</summary>
        public static bool Write(uint address, int value)
        {
            lock (_lock)
            {
                EnsureOpen();
                if (_handle == new IntPtr(-1)) return false;

                try
                {
                    byte[] input = new byte[8];
                    BitConverter.GetBytes(address).CopyTo(input, 0);
                    BitConverter.GetBytes((uint)value).CopyTo(input, 4);
                    byte[] output = new byte[8];
                    uint returned = 0;

                    return DeviceIoControl(_handle, IOCTL_EC_WRITE, input, 8, output, 8, ref returned, IntPtr.Zero);
                }
                catch (Exception ex)
                {
                    Logger.WriteLine("UniwillEC write: " + ex.Message);
                    return false;
                }
            }
        }

        /// <summary>Read a big-endian 16-bit value, as used by the fan tachometers.</summary>
        public static int ReadWordBE(uint address)
        {
            int high = Read(address);
            int low = Read(address + 1);
            if (high < 0 || low < 0) return -1;
            return (high << 8) | low;
        }

        public static void Dispose()
        {
            lock (_lock)
            {
                if (_handle != new IntPtr(-1)) CloseHandle(_handle);
                _handle = new IntPtr(-1);
                _tried = false;
            }
        }
    }
}
