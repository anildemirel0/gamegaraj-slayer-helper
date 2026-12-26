using System.Management;

namespace GHelper.Uniwill
{
    /// <summary>
    /// Fn+F5 on Uniwill EC laptops.
    ///
    /// The key never reaches the keyboard driver. The EC reports it as a WMI event
    /// (GUID ABBC0F72-..., value 0xB7), and only while both conditions hold:
    ///
    ///   * 0x0741 bit0 = 1  (set here)
    ///   * 0x07C3 = 4       (charge gate, kept open by <see cref="UniwillCharge"/>)
    ///
    /// Both are volatile, so <see cref="Refresh"/> has to run periodically and after resume.
    /// </summary>
    public static class UniwillHotkeys
    {
        private const string EventClass = "AcpiTest_EventULong";
        private const uint EventFnF5 = 0xB7;
        private const uint EventBacklightFirst = 0x3B; // backlight level 0..4 set by the Fn keys
        private const uint EventBacklightLast = 0x3F;

        private static readonly object _lock = new();
        private static ManagementEventWatcher? _watcher;
        private static Action? _onFnF5;
        private static bool _restoreBit;

        public static void Start(Action onFnF5)
        {
            lock (_lock)
            {
                if (_watcher is not null) return;
                _onFnF5 = onFnF5;

                try
                {
                    _watcher = new ManagementEventWatcher(
                        new ManagementScope(@"root\wmi"),
                        new WqlEventQuery("SELECT * FROM " + EventClass));
                    _watcher.EventArrived += EventArrived;
                    _watcher.Start();
                    Logger.WriteLine("UniwillHotkeys: listening");
                }
                catch (Exception ex)
                {
                    Logger.WriteLine("UniwillHotkeys: " + ex.Message);
                    _watcher?.Dispose();
                    _watcher = null;
                    return;
                }
            }

            Refresh();
        }

        /// <summary>Turn key reporting on again if the EC dropped it.</summary>
        public static void Refresh()
        {
            lock (_lock)
            {
                if (_watcher is null) return;

                int value = UniwillEC.Read(UniwillReg.AP_OEM);
                if (value < 0 || (value & UniwillReg.AP_OEM_MANUAL_CTRL) != 0) return;

                bool ok = UniwillEC.Write(UniwillReg.AP_OEM, value | UniwillReg.AP_OEM_MANUAL_CTRL);
                if (ok) _restoreBit = true;
                Logger.WriteLine($"UniwillHotkeys: reporting on (was 0x{value:X2}, ok={ok})");
            }
        }

        public static void Stop()
        {
            lock (_lock)
            {
                if (_watcher is null) return;

                if (_restoreBit)
                {
                    int value = UniwillEC.Read(UniwillReg.AP_OEM);
                    if (value >= 0) UniwillEC.Write(UniwillReg.AP_OEM, value & ~UniwillReg.AP_OEM_MANUAL_CTRL);
                    _restoreBit = false;
                }

                _watcher.EventArrived -= EventArrived;
                _watcher.Dispose();
                _watcher = null;
                Logger.WriteLine("UniwillHotkeys: stopped");
            }
        }

        private static void EventArrived(object sender, EventArrivedEventArgs e)
        {
            try
            {
                uint code = Convert.ToUInt32(e.NewEvent["ULong"]);
                Logger.WriteLine($"UniwillHotkeys: event 0x{code:X2}");
                if (code == EventFnF5) Task.Run(() => _onFnF5?.Invoke());
                else if (code >= EventBacklightFirst && code <= EventBacklightLast) Task.Run(UniwillKeyboard.SyncFromHardware);
            }
            catch (Exception ex)
            {
                Logger.WriteLine("UniwillHotkeys event: " + ex.Message);
            }
        }
    }
}
