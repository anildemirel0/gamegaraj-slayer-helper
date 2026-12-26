// SPDX-License-Identifier: GPL-2.0
/*
 * Restricted EC access for the GameGaraj Slayer X7T-5060 (Uniwill platform).
 *
 * /dev/slayer_ec (root only): the file offset is the EC address, each byte read
 * or written is one register. Only registers verified by the Windows port are
 * writable, so a userspace bug cannot reach the rest of the EC.
 *
 *  - most registers: ACPI methods ECRR / ECRW of the INOU0000 device
 *  - 0x087F, 0x1804, 0x1809: WMI mailbox, direct access does not work
 *
 * Writing 30..200 to 0x1804 drives both fans, writing 0 returns them to the
 * firmware. They also return when the device is closed, before suspend, and when
 * no value was written for FAN_WATCHDOG_SECONDS.
 *
 * Fn+F5 and a few other Fn keys are only reported (as WMI events) while the EC
 * is in manual mode, so the module turns that on and reports them as key presses.
 */
#include <linux/acpi.h>
#include <linux/atomic.h>
#include <linux/delay.h>
#include <linux/bits.h>
#include <linux/dmi.h>
#include <linux/fs.h>
#include <linux/input.h>
#include <linux/miscdevice.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/slab.h>
#include <linux/suspend.h>
#include <linux/uaccess.h>
#include <linux/workqueue.h>

#define EC_HID			"INOU0000"
#define EC_WMI_GUID		"ABBC0F6F-8EA1-11D1-00A0-C90629100000"
#define EC_WMI_METHOD		4
#define EC_WMI_ERROR		0xfefefefeU
#define EC_SPACE		0x2000

#define EC_EVENT_GUID		"ABBC0F72-8EA1-11D1-00A0-C90629100000"
#define EC_EVENT_RFKILL		0xa4
#define EC_EVENT_FN_F5		0xb7
#define EC_AP_OEM		0x0741
#define EC_AP_OEM_MANUAL	BIT(0)

#define EC_CHARGE_STORED	0x087f

#define EC_FN_LOCK		0x074e
#define EC_FN_LOCK_STATUS	BIT(4)
#define EC_PWM_1		0x1804
#define EC_PWM_2		0x1809
#define EC_FAN_MODE		0x0751
#define EC_FAN_MODE_BOOST	BIT(6)

#define FAN_WATCHDOG_SECONDS	10
#define FAN_RENEW_SECONDS	(50 * 60)

static bool force;
module_param(force, bool, 0444);
MODULE_PARM_DESC(force, "Load on machines other than the Slayer X7T-5060");

static struct acpi_device *ec_adev;
static DEFINE_MUTEX(ec_lock);
static atomic_t ec_opened = ATOMIC_INIT(0);
static bool fan_manual;
static bool suspending;
static unsigned long fan_renew_at;
static struct input_dev *hotkeys;

static void fan_watchdog_fn(struct work_struct *work);
static DECLARE_DELAYED_WORK(fan_watchdog, fan_watchdog_fn);

static bool ec_is_mailbox(u16 addr)
{
	return addr == EC_CHARGE_STORED || addr == EC_PWM_1 || addr == EC_PWM_2;
}

static bool ec_readable(u16 addr)
{
	return (addr >= 0x0400 && addr <= 0x0fff) || ec_is_mailbox(addr);
}

static bool ec_writable(u16 addr, u8 val)
{
	switch (addr) {
	case EC_FN_LOCK:		/* only the lock bit is used */
	case 0x0767:			/* trigger: RGB apply */
	case 0x078c:			/* keyboard status / brightness */
		return true;
	case 0x0769 ... 0x076b:		/* keyboard red, green, blue */
		return val <= 50;
	case 0x07b9:			/* charge limit */
	case EC_CHARGE_STORED:
		return val == 0 || (val >= 40 && val <= 100);
	case 0x07c3:			/* charge limit gate */
		return val == 0 || val == 4;
	case EC_PWM_1:
		return val == 0 || (val >= 30 && val <= 200);
	default:
		return false;
	}
}

static int ec_wmi_call(u16 addr, u8 val, bool read, u8 *result)
{
	struct acpi_buffer out = { ACPI_ALLOCATE_BUFFER, NULL };
	u8 args[40] = {};
	struct acpi_buffer in = { sizeof(args), args };
	union acpi_object *obj;
	acpi_status status;
	u32 ret = EC_WMI_ERROR;

	args[0] = addr & 0xff;
	args[1] = addr >> 8;
	if (read)
		args[5] = 1;
	else
		args[2] = val;

	status = wmi_evaluate_method(EC_WMI_GUID, 0, EC_WMI_METHOD, &in, &out);
	if (ACPI_FAILURE(status))
		return -EIO;

	obj = out.pointer;
	if (obj && obj->type == ACPI_TYPE_INTEGER)
		ret = obj->integer.value;
	else if (obj && obj->type == ACPI_TYPE_BUFFER && obj->buffer.length >= 4)
		memcpy(&ret, obj->buffer.pointer, 4);
	kfree(obj);

	if (ret == EC_WMI_ERROR)
		return -EIO;
	if (result)
		*result = ret & 0xff;
	return 0;
}

static int ec_read_reg(u16 addr, u8 *val)
{
	union acpi_object arg = { .integer = { ACPI_TYPE_INTEGER, addr } };
	struct acpi_object_list args = { 1, &arg };
	unsigned long long result;

	if (ec_is_mailbox(addr))
		return ec_wmi_call(addr, 0, true, val);

	if (ACPI_FAILURE(acpi_evaluate_integer(ec_adev->handle, "ECRR", &args, &result)))
		return -EIO;
	*val = result & 0xff;
	return 0;
}

static int ec_write_reg(u16 addr, u8 val)
{
	union acpi_object arg[2] = {
		{ .integer = { ACPI_TYPE_INTEGER, addr } },
		{ .integer = { ACPI_TYPE_INTEGER, val } },
	};
	struct acpi_object_list args = { 2, arg };

	if (ec_is_mailbox(addr))
		return ec_wmi_call(addr, val, false, NULL);

	if (ACPI_FAILURE(acpi_evaluate_object(ec_adev->handle, "ECRW", &args, NULL)))
		return -EIO;
	return 0;
}

static int ec_update_bits(u16 addr, u8 mask, bool set)
{
	u8 old, new;
	int ret;

	ret = ec_read_reg(addr, &old);
	if (ret)
		return ret;
	new = set ? old | mask : old & ~mask;
	return new == old ? 0 : ec_write_reg(addr, new);
}

/*
 * The EC only keeps a written PWM while its boost mode is on. Boost on its own
 * means full speed, so it is safe if the PWM write that follows fails.
 * Called with ec_lock held; val 0 returns the fans to the firmware.
 */
static int ec_set_fan(u8 val)
{
	int ret;

	if (!val) {
		ret = ec_update_bits(EC_FAN_MODE, EC_FAN_MODE_BOOST, false);
		if (!ret)
			fan_manual = false;
		return ret;
	}

	if (suspending)
		return -EBUSY;

	/* The EC ends boost control after about an hour unless it is restarted. */
	if (fan_manual && time_after(jiffies, fan_renew_at)) {
		ret = ec_update_bits(EC_FAN_MODE, EC_FAN_MODE_BOOST, false);
		if (ret)
			return ret;
		fan_manual = false;
		msleep(1);
	}
	if (!fan_manual)
		fan_renew_at = jiffies + FAN_RENEW_SECONDS * HZ;

	fan_manual = true;
	mod_delayed_work(system_wq, &fan_watchdog, FAN_WATCHDOG_SECONDS * HZ);
	ret = ec_update_bits(EC_FAN_MODE, EC_FAN_MODE_BOOST, true);
	if (!ret)
		ret = ec_write_reg(EC_PWM_1, val);
	if (!ret)
		ret = ec_write_reg(EC_PWM_2, val);
	return ret;
}

static void ec_release_fan(const char *reason)
{
	mutex_lock(&ec_lock);
	if (fan_manual) {
		pr_info("slayer_ec: %s, fans returned to firmware\n", reason);
		if (ec_set_fan(0)) {
			pr_err("slayer_ec: could not release fans, retrying\n");
			mod_delayed_work(system_wq, &fan_watchdog, HZ);
		}
	}
	mutex_unlock(&ec_lock);
}

static void fan_watchdog_fn(struct work_struct *work)
{
	ec_release_fan("service stopped responding");
}

static void hotkey_notify(union acpi_object *obj, void *context)
{
	unsigned int key;

	if (!obj || obj->type != ACPI_TYPE_INTEGER)
		return;

	switch (obj->integer.value) {
	case EC_EVENT_FN_F5:
		key = KEY_F21;		/* XF86TouchpadToggle; X11 cannot see codes above 247 */
		break;
	case EC_EVENT_RFKILL:
		key = KEY_RFKILL;
		break;
	default:
		pr_debug("slayer_ec: event 0x%llx\n", obj->integer.value);
		return;
	}
	input_report_key(hotkeys, key, 1);
	input_sync(hotkeys);
	input_report_key(hotkeys, key, 0);
	input_sync(hotkeys);
}

static int hotkey_set_manual(bool enable)
{
	int ret;

	mutex_lock(&ec_lock);
	ret = ec_update_bits(EC_AP_OEM, EC_AP_OEM_MANUAL, enable);
	mutex_unlock(&ec_lock);
	return ret;
}

/* Failure is not fatal: fans and keyboard work without the hotkeys. */
static void hotkey_init(void)
{
	hotkeys = input_allocate_device();
	if (!hotkeys)
		return;
	hotkeys->name = "Slayer X7T-5060 hotkeys";
	hotkeys->phys = "slayer_ec/input0";
	hotkeys->id.bustype = BUS_HOST;
	input_set_capability(hotkeys, EV_KEY, KEY_F21);
	input_set_capability(hotkeys, EV_KEY, KEY_RFKILL);
	if (input_register_device(hotkeys)) {
		input_free_device(hotkeys);
		goto err;
	}
	if (ACPI_FAILURE(wmi_install_notify_handler(EC_EVENT_GUID, hotkey_notify, NULL)))
		goto err_unregister;
	if (!hotkey_set_manual(true))
		return;

	wmi_remove_notify_handler(EC_EVENT_GUID);
err_unregister:
	input_unregister_device(hotkeys);
err:
	hotkeys = NULL;
	pr_warn("slayer_ec: Fn hotkeys not available\n");
}

static void hotkey_exit(void)
{
	if (!hotkeys)
		return;
	hotkey_set_manual(false);
	wmi_remove_notify_handler(EC_EVENT_GUID);
	input_unregister_device(hotkeys);
}

static int ec_pm_notify(struct notifier_block *nb, unsigned long event, void *data)
{
	bool prepare = event == PM_SUSPEND_PREPARE || event == PM_HIBERNATION_PREPARE;

	mutex_lock(&ec_lock);
	suspending = prepare;
	mutex_unlock(&ec_lock);
	if (prepare)
		ec_release_fan("suspending");
	else if (hotkeys)
		hotkey_set_manual(true);	/* the EC may forget it during sleep */
	return NOTIFY_DONE;
}

static struct notifier_block ec_pm_nb = { .notifier_call = ec_pm_notify };

static int ec_fop_open(struct inode *inode, struct file *file)
{
	return atomic_cmpxchg(&ec_opened, 0, 1) ? -EBUSY : 0;
}

static int ec_fop_release(struct inode *inode, struct file *file)
{
	ec_release_fan("device closed");
	atomic_set(&ec_opened, 0);
	return 0;
}

static ssize_t ec_fop_read(struct file *file, char __user *buf, size_t count, loff_t *ppos)
{
	loff_t pos = *ppos;
	size_t done;
	int ret = 0;
	u8 val;

	if (pos < 0 || pos >= EC_SPACE)
		return 0;
	count = min_t(size_t, count, EC_SPACE - pos);

	for (done = 0; done < count; done++) {
		if (!ec_readable(pos + done)) {
			ret = -EPERM;
			break;
		}
		if (mutex_lock_interruptible(&ec_lock)) {
			ret = -ERESTARTSYS;
			break;
		}
		ret = ec_read_reg(pos + done, &val);
		mutex_unlock(&ec_lock);
		if (ret)
			break;
		if (put_user(val, buf + done)) {
			ret = -EFAULT;
			break;
		}
	}
	*ppos = pos + done;
	return done ? done : ret;
}

static ssize_t ec_fop_write(struct file *file, const char __user *buf, size_t count, loff_t *ppos)
{
	loff_t pos = *ppos;
	int ret;
	u8 val;

	if (count != 1 || pos < 0 || pos >= EC_SPACE)
		return -EINVAL;
	if (get_user(val, buf))
		return -EFAULT;
	if (!ec_writable(pos, val))
		return -EPERM;

	if (mutex_lock_interruptible(&ec_lock))
		return -ERESTARTSYS;
	if (pos == EC_PWM_1)
		ret = ec_set_fan(val);
	else if (pos == EC_FN_LOCK)
		ret = ec_update_bits(EC_FN_LOCK, EC_FN_LOCK_STATUS, val & EC_FN_LOCK_STATUS);
	else
		ret = ec_write_reg(pos, val);
	mutex_unlock(&ec_lock);
	if (ret)
		return ret;

	*ppos = pos + 1;
	return 1;
}

static loff_t ec_fop_llseek(struct file *file, loff_t off, int whence)
{
	return fixed_size_llseek(file, off, whence, EC_SPACE);
}

static const struct file_operations ec_fops = {
	.owner = THIS_MODULE,
	.open = ec_fop_open,
	.release = ec_fop_release,
	.read = ec_fop_read,
	.write = ec_fop_write,
	.llseek = ec_fop_llseek,
};

static struct miscdevice ec_misc = {
	.minor = MISC_DYNAMIC_MINOR,
	.name = "slayer_ec",
	.fops = &ec_fops,
	.mode = 0600,
};

static const struct dmi_system_id ec_dmi_table[] = {
	{
		.ident = "GameGaraj Slayer X7T-5060",
		.matches = {
			DMI_EXACT_MATCH(DMI_SYS_VENDOR, "GAME GARAJ"),
			DMI_EXACT_MATCH(DMI_PRODUCT_NAME, "SLAYER X7T-5060"),
		},
	},
	{ }
};
MODULE_DEVICE_TABLE(dmi, ec_dmi_table);

static int __init slayer_ec_init(void)
{
	int ret = -ENODEV;
	u8 project;

	if (!force && !dmi_check_system(ec_dmi_table))
		return -ENODEV;

	ec_adev = acpi_dev_get_first_match_dev(EC_HID, NULL, -1);
	if (!ec_adev)
		return -ENODEV;

	if (!acpi_has_method(ec_adev->handle, "ECRR") ||
	    !acpi_has_method(ec_adev->handle, "ECRW")) {
		pr_err("slayer_ec: ECRR/ECRW methods not found\n");
		goto err_put;
	}

	ret = ec_read_reg(0x0740, &project);
	if (ret)
		goto err_put;

	if (!wmi_has_guid(EC_WMI_GUID))
		pr_warn("slayer_ec: WMI mailbox missing\n");

	hotkey_init();

	ret = register_pm_notifier(&ec_pm_nb);
	if (ret)
		goto err_hotkeys;

	ret = misc_register(&ec_misc);
	if (ret)
		goto err_pm;

	pr_info("slayer_ec: ready (project 0x%02x)\n", project);
	return 0;

err_pm:
	unregister_pm_notifier(&ec_pm_nb);
err_hotkeys:
	hotkey_exit();
err_put:
	acpi_dev_put(ec_adev);
	return ret;
}

static void __exit slayer_ec_exit(void)
{
	misc_deregister(&ec_misc);
	unregister_pm_notifier(&ec_pm_nb);
	hotkey_exit();
	ec_release_fan("unloading");
	cancel_delayed_work_sync(&fan_watchdog);
	acpi_dev_put(ec_adev);
}

module_init(slayer_ec_init);
module_exit(slayer_ec_exit);

MODULE_DESCRIPTION("Restricted EC access for the GameGaraj Slayer X7T-5060");
MODULE_LICENSE("GPL");
