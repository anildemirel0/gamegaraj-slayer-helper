// SPDX-License-Identifier: GPL-2.0
/*
 * Restricted EC access for the GameGaraj Slayer X7T-5060 (Uniwill platform).
 *
 * /dev/slayer_ec (root only): the file offset is the EC address, each byte read
 * or written is one register. Only registers verified by the Windows port are
 * writable, so a userspace bug cannot reach the rest of the EC.
 *
 *  - most registers: ACPI methods ECRR / ECRW of the INOU0000 device
 *  - 0x087F, 0x1804, 0x1809: WMI mailbox, they are outside the direct window
 */
#include <linux/acpi.h>
#include <linux/dmi.h>
#include <linux/fs.h>
#include <linux/miscdevice.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/slab.h>
#include <linux/uaccess.h>

#define EC_HID			"INOU0000"
#define EC_WMI_GUID		"ABBC0F6F-8EA1-11D1-00A0-C90629100000"
#define EC_WMI_METHOD		4
#define EC_WMI_ERROR		0xfefefefeU
#define EC_SPACE		0x2000

#define EC_CHARGE_STORED	0x087f
#define EC_PWM_1		0x1804
#define EC_PWM_2		0x1809

static bool force;
module_param(force, bool, 0444);
MODULE_PARM_DESC(force, "Load on machines other than the Slayer X7T-5060");

static struct acpi_device *ec_adev;
static DEFINE_MUTEX(ec_lock);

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
	case EC_PWM_2:
		return val >= 30 && val <= 200;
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
		pr_warn("slayer_ec: WMI mailbox missing, no fan control\n");

	ret = misc_register(&ec_misc);
	if (ret)
		goto err_put;

	pr_info("slayer_ec: ready (project 0x%02x)\n", project);
	return 0;

err_put:
	acpi_dev_put(ec_adev);
	return ret;
}

static void __exit slayer_ec_exit(void)
{
	misc_deregister(&ec_misc);
	acpi_dev_put(ec_adev);
}

module_init(slayer_ec_init);
module_exit(slayer_ec_exit);

MODULE_DESCRIPTION("Restricted EC access for the GameGaraj Slayer X7T-5060");
MODULE_LICENSE("GPL");
