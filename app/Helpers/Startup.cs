using GHelper.Helpers;
using Microsoft.Win32.TaskScheduler;
using System.Diagnostics;
using System.Reflection;
using System.Security.Principal;

public class Startup
{

    static string taskName = "GHelper";
    static string chargeTaskName = taskName + "Charge";
    static string shortcutTaskName = taskName + " Shortcut";

    /// <summary>
    /// Name of the on-demand task the desktop shortcut runs. Starting an existing task
    /// needs no elevation, which is what lets the shortcut open an elevated instance
    /// without a UAC prompt.
    /// </summary>
    public static string ShortcutTaskName => shortcutTaskName;
    static string strExeFilePath = Application.ExecutablePath.Trim();
    static string userTaskName = taskName + "_" + WindowsIdentity.GetCurrent().User.Value;

    static Microsoft.Win32.TaskScheduler.Task? GetUserTask(TaskService taskService)
    {
        try
        {
            var task = taskService.GetTask(userTaskName);
            if (task != null) return task;

            var legacy = taskService.GetTask(taskName);
            var owner = legacy?.Definition.Principal.UserId ?? "";
            if (owner == WindowsIdentity.GetCurrent().User.Value ||
                string.Equals(owner.Split('\\').Last(), Environment.UserName, StringComparison.OrdinalIgnoreCase))
                return legacy;
        }
        catch (Exception e)
        {
            Logger.WriteLine("Can't read startup task: " + e.Message);
        }

        return null;
    }

    /// <summary>
    /// True when the shortcut task exists and starts this very executable.
    /// </summary>
    public static bool IsShortcutTaskCurrent()
    {
        try
        {
            using (TaskService taskService = new TaskService())
            {
                var action = taskService.GetTask(shortcutTaskName)?.Definition.Actions.FirstOrDefault() as ExecAction;
                return action is not null && strExeFilePath.Equals(action.Path, StringComparison.OrdinalIgnoreCase);
            }
        }
        catch (Exception e)
        {
            Logger.WriteLine("Can't read shortcut task: " + e.Message);
            return false;
        }
    }

    public static bool IsScheduled()
    {
        try
        {
            using (TaskService taskService = new TaskService())
                return GetUserTask(taskService) != null;
        }
        catch (Exception e)
        {
            Logger.WriteLine("Can't check startup task status: " + e.Message);
            return false;
        }
    }

    public static void ReScheduleAdmin()
    {
        if (ProcessHelper.IsUserAdministrator() && IsScheduled())
        {
            UnSchedule();
            Schedule();
        }
    }

    public static void StartupCheck()
    {
        using (TaskService taskService = new TaskService())
        {
            var task = GetUserTask(taskService);
            if (task != null)
            {
                try
                {
                    string action = task.Definition.Actions.FirstOrDefault()!.ToString().Trim();
                    bool needsReschedule = false;

                    if (!strExeFilePath.Equals(action, StringComparison.OrdinalIgnoreCase))
                    {
                        if (!File.Exists(action))
                        {
                            Logger.WriteLine("Startup file doesn't exist: " + action);
                            needsReschedule = true;
                        }
                        else
                        {
                            try
                            {
                                var currentVer = Assembly.GetEntryAssembly().GetName().Version;
                                var fv = FileVersionInfo.GetVersionInfo(action).FileVersion.Split('.');
                                var scheduledVer = new Version(
                                    int.Parse(fv[0]),
                                    fv.Length > 1 ? int.Parse(fv[1]) : 0,
                                    fv.Length > 2 ? int.Parse(fv[2]) : 0,
                                    fv.Length > 3 ? int.Parse(fv[3]) : 0
                                );
                                if (currentVer > scheduledVer)
                                {
                                    Logger.WriteLine($"Startup file is older {scheduledVer}, current is {currentVer}");
                                    needsReschedule = true;
                                }
                            }
                            catch (Exception ex)
                            {
                                Logger.WriteLine("Can't compare assembly versions: " + ex.Message);
                            }
                        }
                    }

                    // Created by a copy that ran without administrator rights: the app
                    // would start at logon unable to drive the fans.
                    if (AppConfig.IsUniwill() && ProcessHelper.IsUserAdministrator() && task.Definition.Principal.RunLevel != TaskRunLevel.Highest)
                    {
                        Logger.WriteLine("Startup task has no administrator rights");
                        needsReschedule = true;
                    }

                    if (needsReschedule)
                    {
                        if (task.Definition.Principal.RunLevel == TaskRunLevel.Highest && !ProcessHelper.IsUserAdministrator())
                        {
                            ProcessHelper.RunAsAdmin();
                            return;
                        }
                        Logger.WriteLine("Rescheduling to: " + strExeFilePath);
                        UnSchedule();
                        Schedule();
                    }
                }
                catch (Exception ex)
                {
                    Logger.WriteLine($"Can't check startup task: {ex.Message}");
                }

            }

            // The charge limit task is independent of the autostart task. It has to be
            // created even when the startup task cannot be located (older builds used a
            // different name), otherwise the limit is never re-asserted at boot.
            try
            {
                var chargeTask = taskService.GetTask(chargeTaskName);
                var chargeAction = (chargeTask?.Definition.Actions.FirstOrDefault() as ExecAction)?.Path ?? "";

                if (chargeTask is null || !strExeFilePath.Equals(chargeAction, StringComparison.OrdinalIgnoreCase))
                    ScheduleCharge();
            }
            catch (Exception e)
            {
                Logger.WriteLine("Can't check charge limit task: " + e.Message);
                try { ScheduleCharge(); } catch { }
            }

            // The desktop shortcut relies on this task, so it is kept even when the user
            // disabled autostart. Re-create it when it is missing or points at an older
            // build, otherwise a rebuild would leave the shortcut launching nothing.
            var shortcutTask = taskService.RootFolder.AllTasks.FirstOrDefault(t => t.Name == shortcutTaskName);
            string shortcutAction = shortcutTask?.Definition.Actions.FirstOrDefault()?.ToString().Trim() ?? "";

            if (shortcutTask == null || !strExeFilePath.Equals(shortcutAction, StringComparison.OrdinalIgnoreCase))
                ScheduleShortcut();
        }
    }

    public static void UnscheduleCharge()
    {
        using (TaskService taskService = new TaskService())
        {
            try
            {
                taskService.RootFolder.DeleteTask(chargeTaskName);
            }
            catch (Exception e)
            {
                Logger.WriteLine("Can't remove charge limit task: " + e.Message);
            }
        }
    }

    public static void ScheduleCharge()
    {

        if (strExeFilePath is null) return;

        using (TaskDefinition td = TaskService.Instance.NewTask())
        {
            td.RegistrationInfo.Description = "Slayer Helper Charge Limit";
            td.Triggers.Add(new BootTrigger());
            td.Triggers.Add(new EventTrigger
            {
                Subscription = "<QueryList><Query Id='0' Path='System'><Select Path='System'>*[System[Provider[@Name='Microsoft-Windows-Kernel-Boot'] and EventID=27]]</Select></Query></QueryList>"
            }); 
            td.Actions.Add(strExeFilePath, "charge");

            td.Principal.UserId = "SYSTEM";
            td.Principal.LogonType = TaskLogonType.ServiceAccount;
            td.Principal.RunLevel = TaskRunLevel.Highest;

            td.Settings.MultipleInstances = TaskInstancesPolicy.IgnoreNew;
            td.Settings.StopIfGoingOnBatteries = false;
            td.Settings.DisallowStartIfOnBatteries = false;
            td.Settings.ExecutionTimeLimit = TimeSpan.FromSeconds(30);

            try
            {
                TaskService.Instance.RootFolder.RegisterTaskDefinition(chargeTaskName, td);
                Logger.WriteLine("Charge limit task scheduled: " + strExeFilePath);
            }
            catch (Exception e)
            {
                Logger.WriteLine("Can't create a charge limit task: " + e.Message);
            }
        }
    }

    public static void Schedule()
    {

        using (TaskDefinition td = TaskService.Instance.NewTask())
        {

            td.RegistrationInfo.Description = "Slayer Helper Auto Start";
            td.Triggers.Add(new LogonTrigger { UserId = WindowsIdentity.GetCurrent().Name, Delay = TimeSpan.FromSeconds(1) });
            // ConsoleConnect = fast user switch back; no SessionUnlock, it fires on every unlock
            td.Triggers.Add(new SessionStateChangeTrigger { StateChange = TaskSessionStateChangeType.ConsoleConnect, UserId = WindowsIdentity.GetCurrent().Name, Delay = TimeSpan.FromSeconds(1) });
            td.Actions.Add(strExeFilePath);

            td.Principal.LogonType = TaskLogonType.InteractiveToken;
            if (ProcessHelper.IsUserAdministrator())
                td.Principal.RunLevel = TaskRunLevel.Highest;

            td.Settings.StopIfGoingOnBatteries = false;
            td.Settings.DisallowStartIfOnBatteries = false;
            td.Settings.ExecutionTimeLimit = TimeSpan.Zero;

            try
            {
                TaskService.Instance.RootFolder.RegisterTaskDefinition(userTaskName, td);
                Logger.WriteLine("Startup task scheduled: " + strExeFilePath);
            }
            catch (Exception ex)
            {
                Logger.WriteLine("Can't create startup task: " + ex.Message);
                if (ProcessHelper.IsUserAdministrator())
                    MessageBox.Show("Can't create a start up task. Try running Task Scheduler by hand and manually deleting GHelper task if it exists there.", "Scheduler Error", MessageBoxButtons.OK);
                else
                    ProcessHelper.RunAsAdmin();
            }
        }

        ScheduleCharge();
        ScheduleShortcut();

    }

    /// <summary>
    /// Registers the on-demand task behind the desktop shortcut. It has no trigger, runs
    /// as the current user with the highest available rights, and - crucially - running
    /// an already registered task does not require an elevation prompt.
    /// </summary>
    public static void ScheduleShortcut()
    {
        if (strExeFilePath is null) return;

        using (TaskDefinition td = TaskService.Instance.NewTask())
        {
            td.RegistrationInfo.Description = "Slayer Helper Desktop Shortcut";
            td.Actions.Add(strExeFilePath, "shortcut", Path.GetDirectoryName(strExeFilePath));

            td.Principal.UserId = WindowsIdentity.GetCurrent().Name;
            td.Principal.LogonType = TaskLogonType.InteractiveToken;
            td.Principal.RunLevel = TaskRunLevel.Highest;

            td.Settings.MultipleInstances = TaskInstancesPolicy.Parallel;
            td.Settings.StopIfGoingOnBatteries = false;
            td.Settings.DisallowStartIfOnBatteries = false;
            td.Settings.ExecutionTimeLimit = TimeSpan.Zero;
            td.Settings.AllowDemandStart = true;

            try
            {
                TaskService.Instance.RootFolder.RegisterTaskDefinition(shortcutTaskName, td);
                Logger.WriteLine("Shortcut task scheduled: " + strExeFilePath);
            }
            catch (Exception e)
            {
                Logger.WriteLine("Can't create a shortcut task: " + e.Message);
            }
        }
    }

    public static void UnSchedule()
    {
        using (TaskService taskService = new TaskService())
        {
            try
            {
                taskService.RootFolder.DeleteTask(userTaskName, false);
                if (GetUserTask(taskService) != null) taskService.RootFolder.DeleteTask(taskName);
            }
            catch (Exception)
            {
                if (ProcessHelper.IsUserAdministrator())
                    MessageBox.Show("Can't remove task. Try running Task Scheduler by hand and manually deleting GHelper task if it exists there.", "Scheduler Error", MessageBoxButtons.OK);
                else
                    ProcessHelper.RunAsAdmin();
            }
        }

        UnscheduleCharge();
    }
}
