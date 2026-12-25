using System.Diagnostics;
using System.Runtime.InteropServices;

namespace GHelper.Uniwill
{
    /// <summary>
    /// Low-level keyboard hook for Uniwill / Tongfang Fn hotkeys that do not emit a
    /// standard Windows virtual key or ASUS HID report.
    ///
    /// Verified on GameGaraj Slayer X7T-5060:
    ///   Fn+F5 -> vkCode = 0xFF, scanCode = 0x78, flags = LLKHF_EXTENDED (0x01)
    /// </summary>
    internal static class UniwillHotkeys
    {
        private const int WH_KEYBOARD_LL = 13;
        private const int WM_KEYDOWN = 0x0100;
        private const int WM_SYSKEYDOWN = 0x0104;

        private const int LLKHF_EXTENDED = 0x01;
        private const int LLKHF_INJECTED = 0x10;

        private const int VK_UNASSIGNED = 0xFF;
        private const int SCAN_FN_F5 = 0x78;

        private const long DEBOUNCE_MS = 250;

        private delegate IntPtr LowLevelKeyboardProc(int nCode, IntPtr wParam, IntPtr lParam);

        [DllImport("user32.dll", CharSet = CharSet.Auto, SetLastError = true)]
        private static extern IntPtr SetWindowsHookEx(int idHook, LowLevelKeyboardProc lpfn, IntPtr hMod, uint dwThreadId);

        [DllImport("user32.dll", CharSet = CharSet.Auto, SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool UnhookWindowsHookEx(IntPtr hhk);

        [DllImport("user32.dll", CharSet = CharSet.Auto, SetLastError = true)]
        private static extern IntPtr CallNextHookEx(IntPtr hhk, int nCode, IntPtr wParam, IntPtr lParam);

        [DllImport("kernel32.dll", CharSet = CharSet.Auto, SetLastError = true)]
        private static extern IntPtr GetModuleHandle(string? lpModuleName);

        // Keep a static reference to the delegate so the GC cannot collect it while hooked.
        private static readonly LowLevelKeyboardProc _proc = HookCallback;
        private static IntPtr _hookId = IntPtr.Zero;
        private static Action? _onFnF5;
        private static long _lastFnF5Ms;

        public static void Start(Action onFnF5)
        {
            if (_hookId != IntPtr.Zero) return;

            _onFnF5 = onFnF5;

            using var curProcess = Process.GetCurrentProcess();
            using var curModule = curProcess.MainModule;
            IntPtr hMod = GetModuleHandle(curModule?.ModuleName);

            _hookId = SetWindowsHookEx(WH_KEYBOARD_LL, _proc, hMod, 0);
            if (_hookId == IntPtr.Zero)
            {
                Logger.WriteLine($"UniwillHotkeys: SetWindowsHookEx failed (err {Marshal.GetLastWin32Error()})");
            }
            else
            {
                Logger.WriteLine("UniwillHotkeys: keyboard hook started (Fn+F5)");
            }
        }

        public static void Stop()
        {
            if (_hookId != IntPtr.Zero)
            {
                UnhookWindowsHookEx(_hookId);
                _hookId = IntPtr.Zero;
            }
            _onFnF5 = null;
        }

        private static IntPtr HookCallback(int nCode, IntPtr wParam, IntPtr lParam)
        {
            if (nCode >= 0 && (wParam == (IntPtr)WM_KEYDOWN || wParam == (IntPtr)WM_SYSKEYDOWN))
            {
                int vkCode = Marshal.ReadInt32(lParam);
                int scanCode = Marshal.ReadInt32(lParam, 4);
                int flags = Marshal.ReadInt32(lParam, 8);

                if ((flags & LLKHF_INJECTED) == 0 &&
                    vkCode == VK_UNASSIGNED &&
                    scanCode == SCAN_FN_F5 &&
                    (flags & LLKHF_EXTENDED) != 0)
                {
                    long now = Environment.TickCount64;
                    if (now - _lastFnF5Ms >= DEBOUNCE_MS)
                    {
                        _lastFnF5Ms = now;
                        var handler = _onFnF5;
                        if (handler is not null)
                            Task.Run(handler);
                    }
                }
            }

            return CallNextHookEx(_hookId, nCode, wParam, lParam);
        }
    }
}
