using GHelper.Ally;
using System.Diagnostics;
using System.Management;

namespace GHelper.Helpers
{
    public static class AsusService
    {

        static List<string> services = new() {
                "ArmouryCrateControlInterface",
                "ArmouryCrateProArtService",
                "AsHidService",
                "ASUSOptimization",
                "AsusAppService",
                "ASUSLinkNear",
                "ASUSLinkRemote",
                "ASUSSoftwareManager",
                "ASUSLiveUpdateAgent",
                "ASUSSwitch",
                "ASUSSystemAnalysis",
                "ASUSSystemDiagnosis",
                "ASUSXGMobileService",
                "AsusCertService"
        };

        //"AsusPTPService",

        static List<string> servicesAC = new() {
                "ArmouryCrateSEService",
                "ArmouryCrateService",
                "LightingService",
        };

        private static bool IsRunning(string name)
        {
            var procs = Process.GetProcessesByName(name);
            try { return procs.Length > 0; }
            finally { foreach (var p in procs) p.Dispose(); }
        }

        public static bool IsAsusOptimizationRunning() => IsRunning("AsusOptimization");

        public static bool IsArmouryRunning()
        {
            var acService = IsRunning("ArmouryCrate.Service");
            var lightingService = IsRunning("LightingService");
            Logger.WriteLine($"AC Service: {acService}, Lighting Service: {lightingService}");
            return acService || lightingService;
        }

        public static void RunArmouryUninstaller()
        {
            Process.Start(new ProcessStartInfo("https://dlcdnets.asus.com/pub/ASUS/mb/14Utilities/Armoury_Crate_Uninstall_Tool.zip") { UseShellExecute = true });
        }

        public static bool IsOSDRunning() => IsRunning("AsusOSD");


        private static Dictionary<string, string> GetServiceStates()
        {
            var names = AppConfig.IsStopAC() ? services.Concat(servicesAC) : services;
            var states = new Dictionary<string, string>();
            try
            {
                string filter = string.Join(" OR ", names.Select(name => $"Name='{name}'"));
                using var searcher = new ManagementObjectSearcher($"SELECT Name, State FROM Win32_Service WHERE {filter}");
                foreach (ManagementObject mo in searcher.Get())
                    states[(string)mo["Name"]] = (string)mo["State"];
            }
            catch (Exception ex)
            {
                Logger.WriteLine(ex.Message);
            }
            return states;
        }

        private static List<string> GetRunningServices()
        {
            return GetServiceStates().Where(s => s.Value != "Stopped").Select(s => s.Key).ToList();
        }

        public static int GetRunningCount()
        {
            return GetRunningServices().Count;
        }


        public static void StopAsusServices()
        {
            foreach (string service in GetRunningServices())
            {
                ProcessHelper.StopDisableService(service, servicesAC.Contains(service) ? "Manual" : "Disabled");
            }

            if (GetRunningCount() == 0) AppConfig.Set("services_disabled", 1);

            if (AppConfig.IsAlly()) AllyControl.ApplyMode((ControllerMode)AppConfig.Get("controller_mode", (int)ControllerMode.Auto), true);
        }

        public static void StartAsusServices()
        {
            AppConfig.Set("services_disabled", 0);
            foreach (string service in GetServiceStates().Keys)
            {
                ProcessHelper.StartEnableService(service);
            }
        }

        public static void StopOnStartup()
        {
            if (AppConfig.Is("services_skip")) return;

            if (AppConfig.IsUniwill())
            {
                StopUniwillVendorServices();
                return;
            }

            if (!AppConfig.Is("services_disabled") || !ProcessHelper.IsUserAdministrator()) return;
            if (GetRunningCount() == 0) return;

            Logger.WriteLine("ASUS services revived, re-stopping on startup");
            Task.Run(() =>
            {
                StopAsusServices();
                Program.inputDispatcher?.Init();
            });
        }

        // ---- Uniwill / GameGaraj vendor stack ------------------------------
        //
        // The GameGaraj control center installs a whole background stack that does the
        // same job as G-Helper (fan curves, power modes, battery limit). Running both
        // means two writers racing on the same EC, so the vendor stack is stopped when
        // G-Helper owns the hardware.
        //
        // Two things must NOT be touched:
        //   * UWACPIDriver - our EC bridge (\\.\ACPIDriver) is bound to it
        //   * SenaryAudioApp.Svc - unrelated audio service

        private const string UniwillService = "GCUBridge";
        private const string UniwillTask = "ControlCenter";

        private static readonly string[] UniwillProcesses =
        {
            "GCUService",
            "OSDTpDetect",
            "GCUUtil",
            "GamingCenterU",
            "ControlCenterU"
        };

        /// <summary>True when the OEM control center is currently running.</summary>
        public static bool IsUniwillVendorRunning()
        {
            if (!AppConfig.IsUniwill()) return false;

            try
            {
                if (GetServiceState(UniwillService) is "Running") return true;
            }
            catch { }

            foreach (string name in UniwillProcesses)
            {
                if (IsRunning(name)) return true;
            }

            return false;
        }

        private static string? GetServiceState(string name)
        {
            try
            {
                using var searcher = new ManagementObjectSearcher(
                    $"SELECT State FROM Win32_Service WHERE Name='{name}'");

                foreach (ManagementObject mo in searcher.Get())
                {
                    using (mo) return mo["State"]?.ToString();
                }
            }
            catch (Exception ex)
            {
                Logger.WriteLine("Service state: " + ex.Message);
            }

            return null;
        }

        public static void StopUniwillVendorServices()
        {
            if (!AppConfig.IsUniwill()) return;
            if (AppConfig.Is("oem_services_skip")) return;
            if (!ProcessHelper.IsUserAdministrator()) return;

            Task.Run(() =>
            {
                Logger.WriteLine("Stopping Uniwill vendor stack");

                // The scheduled task restarts GCUBridge every minute for the first
                // 10 minutes after boot, so it has to go first or the service comes back.
                ProcessHelper.RunCMD("powershell",
                    $"Disable-ScheduledTask -TaskPath '\\' -TaskName '{UniwillTask}' -ErrorAction SilentlyContinue");

                ProcessHelper.StopDisableService(UniwillService);

                foreach (string name in UniwillProcesses)
                    ProcessHelper.KillByName(name);

                Logger.WriteLine("Uniwill vendor stack stopped");
            });
        }

        public static void StartUniwillVendorServices()
        {
            if (!AppConfig.IsUniwill()) return;

            ProcessHelper.RunCMD("powershell",
                $"Enable-ScheduledTask -TaskPath '\\' -TaskName '{UniwillTask}' -ErrorAction SilentlyContinue");

            ProcessHelper.StartEnableService(UniwillService);

            Logger.WriteLine("Uniwill vendor stack re-enabled");
        }

    }

}