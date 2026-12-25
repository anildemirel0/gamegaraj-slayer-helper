using GHelper.Display;
using GHelper.Gpu.NVidia;
using GHelper.Helpers;
using GHelper.USB;
using System.Diagnostics;

namespace GHelper.Gpu
{
    public class GPUModeControl
    {
        SettingsForm settings;

        public static int gpuMode;
        public static bool? gpuExists = null;

        static bool nvRestartPending;


        public GPUModeControl(SettingsForm settingsForm)
        {
            settings = settingsForm;
        }

        public void InitGPUMode()
        {
            if (AppConfig.NoGpu())
            {
                settings.HideGPUModes(false);
                return;
            }

            int eco = Program.acpi.DeviceGet(AsusACPI.GPUEco);
            int mux = Program.acpi.DeviceGet(AsusACPI.GPUMux);

            Logger.WriteLine("Eco flag : " + eco);
            Logger.WriteLine("Mux flag : " + mux);

            // The "eco half-state" repair is an ASUS-specific workaround: on those
            // machines the dGPU can be left half-powered after an eco toggle. Uniwill
            // eco is a plain PnP disable, so there is no equivalent state to repair.
            if (eco == 1 && HardwareControl.GpuControl?.IsValid == true && !AppConfig.IsUniwill())
            {
                Logger.WriteLine("Eco half-state");
                if (AppConfig.IsEcoBootFix())
                {
                    HardwareControl.DisposeGpuControl();
                    Task.Run(() => Program.acpi.DeviceSet(AsusACPI.GPUEco, eco, "GPUEco Force Fix"));
                }
            }

            settings.VisualiseGPUButtons(eco >= 0, mux >= 0);

            if (mux == 0)
            {
                gpuMode = AsusACPI.GPUModeUltimate;
            }
            else
            {
                if (eco == 1)
                    gpuMode = AsusACPI.GPUModeEco;
                else
                    gpuMode = AsusACPI.GPUModeStandard;

                // GPU mode not supported
                if (eco < 0 && mux < 0)
                {
                    if (gpuExists is null) gpuExists = Program.acpi.GetFan(AsusFan.GPU) >= 0;
                    settings.HideGPUModes((bool)gpuExists);
                }
            }

            AppConfig.Set("gpu_mode", gpuMode);
            settings.VisualiseGPUMode(gpuMode);

            Aura.CustomRGB.ApplyGPUColor(gpuMode);

            CheckGpuError();

        }



        public void SetGPUMode(int GPUMode, int auto = 0)
        {

            int CurrentGPU = AppConfig.Get("gpu_mode");
            AppConfig.Set("gpu_auto", auto);

            if (CurrentGPU == GPUMode)
            {
                settings.VisualiseGPUMode();
                return;
            }

            var restart = false;
            var changed = false;

            int status;

            if (CurrentGPU == AsusACPI.GPUModeUltimate)
            {
                DialogResult dialogResult = settings.ShowMessage(Properties.Strings.AlertUltimateOff, Properties.Strings.AlertUltimateTitle, MessageBoxButtons.YesNo);
                if (dialogResult == DialogResult.Yes)
                {
                    status = Program.acpi.DeviceSet(AsusACPI.GPUMux, 1, "GPUMux");
                    restart = true;
                    changed = true;
                }
            }
            else if (GPUMode == AsusACPI.GPUModeUltimate)
            {
                if (Program.acpi.DeviceGet(AsusACPI.GPUMux) < 0)
                {
                    Logger.WriteLine("Mux not supported");
                    settings.VisualiseGPUMode();
                    return;
                }

                DialogResult dialogResult = settings.ShowMessage(Properties.Strings.AlertUltimateOn, Properties.Strings.AlertUltimateTitle, MessageBoxButtons.YesNo);
                if (dialogResult == DialogResult.Yes)
                {
                    Program.acpi.SetGPUEco(0);
                    Thread.Sleep(500);

                    int eco = Program.acpi.DeviceGet(AsusACPI.GPUEco);
                    Logger.WriteLine("Eco flag : " + eco);
                    if (eco == 1)
                    {
                        settings.VisualiseGPUMode();
                        return;
                    }

                    status = Program.acpi.DeviceSet(AsusACPI.GPUMux, 0, "GPUMux");
                    restart = true;
                    changed = true;
                }

            }
            else if (GPUMode == AsusACPI.GPUModeEco)
            {
                settings.VisualiseGPUMode(GPUMode);
                SetGPUEco(1);
                changed = true;
            }
            else if (GPUMode == AsusACPI.GPUModeStandard)
            {
                settings.VisualiseGPUMode(GPUMode);
                SetGPUEco(0);
                changed = true;
            }

            if (changed)
            {
                AppConfig.Set("gpu_mode", GPUMode);
            }

            if (restart)
            {
                settings.VisualiseGPUMode();
                Process.Start("shutdown", "/r /t 1");
            }

        }



        public void SetGPUEco(int eco)
        {

            settings.LockGPUModes();

            Task.Run(async () =>
            {

                int status = 1;

                Program.modeControl.WaitForApply();

                if (eco == 1)
                {
                    HardwareControl.KillGPUApps();
                    HardwareControl.DisposeGpuControl();
                    if (AppConfig.IsNVPlatform()) NvidiaGpuControl.StopNVService();
                }

                Logger.WriteLine($"Running eco command {eco}");

                try
                {

                    status = AppConfig.IsUniwill() ? SetGPUEcoUniwill(eco) : Program.acpi.SetGPUEco(eco);
                    await Task.Delay(TimeSpan.FromMilliseconds(AppConfig.Get("refresh_delay", 500)));

                    settings.Invoke(delegate
                    {
                        InitGPUMode();
                        ScreenControl.AutoScreen();
                    });

                    if (eco == 0)
                    {
                        if ((AppConfig.IsNVPlatform() || nvRestartPending) && ProcessHelper.IsUserAdministrator())
                        {
                            settings.LockGPUModes(Properties.Strings.RestartingNVServices);
                            await Task.Delay(TimeSpan.FromMilliseconds(AppConfig.Get("nv_delay", 5000)));
                            if (AppConfig.IsNVPlatform()) NvidiaGpuControl.RestartNVService();
                            else NvidiaGpuControl.RestartNvContainer();
                            nvRestartPending = false;
                            settings.Invoke(delegate { InitGPUMode(); });
                            await Task.Delay(TimeSpan.FromMilliseconds(1000));
                        }

                        await HardwareControl.RecreateGpuControlWithRetry(3, 2);
                        if (HardwareControl.GpuControl is null) await HardwareControl.RecreateGpuControlWithRetry(3, 5);
                        CheckGpuError();
                        CheckStandardHalfState();
                    }

                    if (AppConfig.IsModeReapply())
                    {
                        await Task.Delay(TimeSpan.FromMilliseconds(1000));
                        Program.modeControl.AutoPerformance();
                    } else
                    {
                        Program.modeControl.SetGPUClocks(false);
                    }
                }
                catch (Exception ex)
                {
                    Logger.WriteLine("Error setting GPU Eco: " + ex.Message);
                }

            });


        }

        public static bool IsPlugged() =>
            Program.currentSource == Program.PowerSource.Barrel ||
            (Program.currentSource == Program.PowerSource.USBC && !AppConfig.Is("optimized_usbc"));

        public static bool suspended = false;

        public bool AutoGPUMode(bool optimized = false, int delay = 0)
        {

            bool GpuAuto = AppConfig.Is("gpu_auto");
            bool ForceGPU = AppConfig.IsForceSetGPUMode() && !GpuAuto;

            int GpuMode = AppConfig.Get("gpu_mode");

            if (!GpuAuto && !ForceGPU) return false;

            if (suspended)
            {
                Logger.WriteLine("Skipping GPU Mode switch: Suspend");
                return false;
            }

            int eco = Program.acpi.DeviceGet(AsusACPI.GPUEco);
            int mux = Program.acpi.DeviceGet(AsusACPI.GPUMux);

            if (mux == 0)
            {
                if (optimized) SetGPUMode(AsusACPI.GPUModeStandard, 1);
                return false;
            }
            else
            {

                if (eco == 1)
                    if ((GpuAuto && IsPlugged()) || (ForceGPU && GpuMode == AsusACPI.GPUModeStandard))
                    {
                        if (delay > 0) Thread.Sleep(delay);
                        SetGPUEco(0);
                        return true;
                    }
                if (eco == 0)
                    if ((GpuAuto && !IsPlugged()) || (ForceGPU && GpuMode == AsusACPI.GPUModeEco))
                    {

                        if (Program.acpi.IsXGConnected()) return false;
                        if (HardwareControl.IsUsedGPU())
                        {
                            DialogResult dialogResult = settings.ShowMessage(Properties.Strings.AlertDGPU, Properties.Strings.AlertDGPUTitle, MessageBoxButtons.YesNo);
                            if (dialogResult == DialogResult.No) return false;
                        }
                        else if (GpuAuto && Program.acpi.IsExternalDisplayConnected())
                        {
                            DialogResult dialogResult = settings.ShowMessage(Properties.Strings.AlertExternalDisplay, Properties.Strings.AlertDGPUTitle, MessageBoxButtons.YesNo);
                            if (dialogResult == DialogResult.No) return false;
                        }

                        if (delay > 0) Thread.Sleep(delay);
                        SetGPUEco(1);
                        return true;
                    }
            }

            return false;

        }


        public void ToggleXGM(bool silent = false)
        {

            Task.Run(async () =>
            {
                settings.LockGPUModes();

                if (Program.acpi.DeviceGet(AsusACPI.GPUXG) == 1)
                {
                    XGM.Reset();
                    HardwareControl.KillGPUApps();

                    if (silent)
                    {
                        Program.acpi.DeviceSet(AsusACPI.GPUXG, 0, "GPU XGM");
                        await Task.Delay(TimeSpan.FromSeconds(15));
                    }
                    else
                    {
                        DialogResult dialogResult = settings.ShowMessage("Did you close all applications running on XG Mobile?", "Disabling XG Mobile", MessageBoxButtons.YesNo);
                        if (dialogResult == DialogResult.Yes)
                        {
                            Program.acpi.DeviceSet(AsusACPI.GPUXG, 0, "GPU XGM");
                            await Task.Delay(TimeSpan.FromSeconds(15));
                            HardwareControl.RecreateGpuControl();
                        }
                    }
                }
                else
                {

                    if (AppConfig.Is("xgm_special"))
                        Program.acpi.DeviceSet(AsusACPI.GPUXG, 0x101, "GPU XGM");
                    else
                        Program.acpi.DeviceSet(AsusACPI.GPUXG, 1, "GPU XGM");

                    XGM.Init();

                    await Task.Delay(TimeSpan.FromSeconds(15));
                    await HardwareControl.RecreateGpuControlWithRetry(6, 5);

                    if (AppConfig.IsApplyFans())
                        XGM.SetFan(AppConfig.GetFanConfig(AsusFan.XGM));

                }

                settings.Invoke(delegate
                {
                    InitGPUMode();
                });
            });
        }

        public void KillGPUApps()
        {
            if (HardwareControl.GpuControl is not null)
            {
                HardwareControl.GpuControl.KillGPUApps();
            }
        }

        // ---- Uniwill dGPU power gating -------------------------------------
        // Uniwill has no EC "eco" register. The OEM control center simply disables
        // the NVIDIA display device through PnP, so we do the same.
        //
        // Detection reads the device's ConfigFlags straight from the registry instead
        // of asking WMI or the PnP cmdlets, for three reasons - all verified on a
        // Slayer X7T-5060:
        //
        //   * Win32_PnPEntity silently omits a "phantom" device, and an Optimus dGPU
        //     in D3cold is exactly that (Problem 45, Present=False). It is therefore
        //     invisible to a WMI query while still being perfectly healthy.
        //   * "Status" is useless as an eco indicator: a healthy D3cold GPU reports
        //     "Unknown"/"Disconnected", which is indistinguishable from a disabled one.
        //   * Get-PnpDevice works but costs a PowerShell process (~700 ms) per call,
        //     which is far too slow for the several calls made during startup.
        //
        // CONFIGFLAG_DISABLED (bit 0 of ConfigFlags) is exactly what pnputil
        // /disable-device sets, and it survives reboot - which is what we want.
        private const string EnumPciPath = @"SYSTEM\CurrentControlSet\Enum\PCI";
        private const int CONFIGFLAG_DISABLED = 0x1;

        // Class GUID of "Display". Distinguishes the GPU itself from its bundled
        // HD-audio function, which also carries a VEN_10DE hardware ID.
        private const string DisplayClassGuid = "{4d36e968-e325-11ce-bfc1-08002be10318}";

        /// <summary>
        /// Every NVIDIA display device, including phantom ones. Returns
        /// (instanceId, disabled) pairs. An empty list means no dGPU exists.
        /// </summary>
        private static List<(string InstanceId, bool Disabled)> QueryNvidiaDevices()
        {
            var result = new List<(string, bool)>();

            try
            {
                using var pci = Microsoft.Win32.Registry.LocalMachine.OpenSubKey(EnumPciPath);
                if (pci is null) return result;

                foreach (string device in pci.GetSubKeyNames())
                {
                    if (!device.StartsWith("VEN_10DE", StringComparison.OrdinalIgnoreCase)) continue;

                    using var deviceKey = pci.OpenSubKey(device);
                    if (deviceKey is null) continue;

                    foreach (string instance in deviceKey.GetSubKeyNames())
                    {
                        using var instanceKey = deviceKey.OpenSubKey(instance);
                        if (instanceKey is null) continue;

                        // Only the graphics function, not the GPU's audio controller.
                        string? classGuid = instanceKey.GetValue("ClassGUID")?.ToString();
                        if (classGuid is null ||
                            !classGuid.Equals(DisplayClassGuid, StringComparison.OrdinalIgnoreCase))
                            continue;

                        object? flags = instanceKey.GetValue("ConfigFlags");
                        bool disabled = flags is int f && (f & CONFIGFLAG_DISABLED) != 0;

                        result.Add(($@"PCI\{device}\{instance}", disabled));
                    }
                }
            }
            catch (Exception ex)
            {
                Logger.WriteLine("Uniwill GPU query: " + ex.Message);
            }

            return result;
        }

        /// <summary>True when the dGPU has been disabled through PnP.</summary>
        public static bool IsUniwillGpuDisabled()
        {
            if (!AppConfig.IsUniwill()) return false;

            foreach (var (_, disabled) in QueryNvidiaDevices())
                if (disabled) return true;

            return false;
        }

        /// <summary>True when an NVIDIA display device is present in the firmware at all.</summary>
        public static bool HasUniwillGpu()
        {
            if (!AppConfig.IsUniwill()) return false;
            return QueryNvidiaDevices().Count > 0;
        }

        private int SetGPUEcoUniwill(int eco)
        {
            try
            {
                var devices = QueryNvidiaDevices();

                if (devices.Count == 0)
                {
                    Logger.WriteLine($"Uniwill GPU eco {eco}: no NVIDIA display device found");
                    return 0;
                }

                // pnputil operates on one instance at a time. The dGPU is a single
                // device, so take the first match that needs the transition.
                string? target = null;

                foreach (var (instanceId, disabled) in devices)
                {
                    if (eco == 1 && !disabled) { target = instanceId; break; }
                    if (eco == 0 && disabled) { target = instanceId; break; }
                }

                if (target is null)
                {
                    // Already in the requested state - report success without touching
                    // anything, which keeps the UI idempotent.
                    Logger.WriteLine($"Uniwill GPU eco {eco}: already in desired state");
                    return 1;
                }

                string verb = eco == 1 ? "/disable-device" : "/enable-device";
                string output = ProcessHelper.RunCMD("pnputil", $"{verb} \"{target}\"", null, 30000);

                Logger.WriteLine($"Uniwill GPU eco {eco}: pnputil {verb} -> {output.Trim()}");

                // A full power-down of the dGPU needs a reboot, exactly like the OEM
                // tool, so the caller is expected to tell the user.
                return 1;
            }
            catch (Exception ex)
            {
                Logger.WriteLine("Uniwill GPU eco error: " + ex.Message);
                return 0;
            }
        }

        public void CaptureNvBootState()
        {
            nvRestartPending = Program.acpi.IsNVidiaGPU() && Program.acpi.DeviceGet(AsusACPI.GPUEco) == 1;
        }

        public void CheckStandardHalfState()
        {
            if (AppConfig.IsUniwill()) return;
            if (gpuMode != AsusACPI.GPUModeStandard || HardwareControl.GpuControl is not null) return;

            Logger.WriteLine("Standard half-state");
            if (!AppConfig.IsStandardForceFix()) return;

            Task.Run(async () =>
            {
                Program.acpi.DeviceSet(AsusACPI.GPUEco, 0, "GPUStandard Force Fix");
                await Task.Delay(TimeSpan.FromMilliseconds(AppConfig.Get("nv_delay", 5000)));
                HardwareControl.RecreateGpuControl();
            });
        }

        public void StandardModeFix()
        {
            if (!AppConfig.IsStandardModeFix()) return;
            if (Program.acpi.DeviceGet(AsusACPI.GPUMux) == 0) return; // Ultimate mode

            Logger.WriteLine("Forcing Standard Mode on shutdown");
            Program.acpi.SetGPUEco(0);
        }

        public static string? gpuError = null;

        public static void CheckGpuError() => Task.Run(() =>
        {
            string? error = DeviceHelper.GetGpuError();
            if (gpuError == error) return;
            gpuError = error;
            if (error != null) Logger.WriteLine(error);
            Program.settingsForm.VisualiseGPUMode();
        });

    }
}
