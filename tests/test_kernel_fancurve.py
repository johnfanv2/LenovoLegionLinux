"""Compile the driver's actual capability functions with hardware-free fixtures.

These tests check configuration/dispatch, not firmware behavior. No kernel module
is loaded and no EC/WMI I/O occurs. Keep expected schemas independent of the
implementation so accidentally exposing a discarded field fails CI.
"""

import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[1] / "kernel_module/legion-laptop.c"


def declaration(source, start):
    return re.search(r"^" + re.escape(start) + r".*?^}(?: __packed)?;", source, re.M | re.S)[0]


def function(source, name):
    match = re.search(r"^static\s+[\w\s*]+\b" + name + r"\s*\([^;{}]*\)\s*\{", source, re.M)
    end = source.index("\n}", match.end()) + len("\n}")
    return source[match.start() : end]


class KernelFanCurveTest(unittest.TestCase):
    def test_capabilities_and_units(self):
        source = SOURCE.read_text()
        code = [
            r"""
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/types.h>
#include <errno.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef uint64_t phys_addr_t;
typedef unsigned short umode_t;
#define container_of(ptr, type, member) ((type *)((char *)(ptr) - offsetof(type, member)))
#define pr_info(...) ((void)0)
#define dev_info(...) ((void)0)
#define sysfs_emit sprintf
#define min(a, b) ((a) < (b) ? (a) : (b))
#define min_t(type, a, b) ((type)min((type)(a), (type)(b)))
#define ARRAY_SIZE(arr) (sizeof(arr) / sizeof((arr)[0]))
#define clamp_t(type, value, low, high) ((type)((value) < (low) ? (low) : ((value) > (high) ? (high) : (value))))
#define __packed __attribute__((packed))
#define U8_MAX UINT8_MAX
#define print_hex_dump(...) ((void)0)
#define pr_warn_once(...) ((void)0)
static bool allow_unvalidated_fancurve;
static bool ec_readonly;
enum { DMI_SYS_VENDOR, DMI_PRODUCT_NAME, DMI_BIOS_VERSION };
struct dmi_system_id { struct { int slot; const char *substr; } matches[4]; };
#define DMI_MATCH(a, b) { a, b }
static const char *dmi_fields[] = { "LENOVO", "", "" };
static int dmi_check_system(const struct dmi_system_id *list) {
    int count = 0;
    for (; list->matches[0].substr; list++) {
        size_t i;
        for (i = 0; i < 4 && list->matches[i].substr; i++)
            if (!strstr(dmi_fields[list->matches[i].slot], list->matches[i].substr)) break;
        count += i == 4 || !list->matches[i].substr;
    }
    return count;
}
"""
        ]
        for name, value in re.findall(r"^#define (\w+)\s+([^\n]+)", source, re.M):
            if name.startswith(
                (
                    "WMI_GUID_",
                    "MINIFANCUVE_ON_COOL_",
                    "EC_LOCKFANCONTROLLER_",
                    "MAXFANCURVESIZE",
                    "FANCURVESIZE_",
                    "FANTABLE_MAX_LEVELS",
                    "FANTABLE_SENSOR_",
                    "MAX_FAN_LEVEL",
                    "TEMP_REGISTER_",
                    "JYCN_",
                    "WMI_METHOD_ID_FAN_SET_TABLE",
                    "WMI_METHOD_ID_GETTHERMALMODE",
                    "WMI_METHOD_ID_GETSMARTFANMODE",
                    "WMI_METHOD_ID_ISSUPPORTOD",
                    "LEGION_WMI_GAMEZONE_GUID",
                )
            ):
                code.append(f"#define {name} {value}")
        for start in (
            "struct ec_register_offsets {",
            "enum access_method {",
            "enum acpi_paths_inventory_ids {",
            "struct model_config {",
            "enum fan_speed_unit {",
            "enum FANCURVE_ATTR {",
            "struct fancurve_point {",
            "struct fancurve {",
            "enum legion_wmi_powermode {",
            "struct fantable_ladder {",
            "struct wmi_fantable_row {",
            "enum OtherMethodFeature {",
        ):
            code.append(declaration(source, start))
        code.append(re.search(r"static const u8 fancurve_level_min\[.*?;", source, re.S)[0])
        code.extend(
            re.findall(
                r"^static const struct dmi_system_id \w+_fancurve_validated\[\] = \{.*?^};", source, re.M | re.S
            )
        )
        for kind in ("ec_register_offsets", "model_config"):
            code.extend(re.findall(r"^static const struct " + kind + r"\s+\w+\s*=\s*\{.*?^\s*};", source, re.M | re.S))
        code.append(
            r"""
struct attribute { umode_t mode; };
struct device;
struct device_attribute {
    struct attribute attr;
    ssize_t (*show)(struct device *, struct device_attribute *, char *);
};
struct sensor_device_attribute_2 { struct device_attribute dev_attr; int nr; int index; };
#define to_sensor_dev_attr_2(attr) container_of(attr, struct sensor_device_attribute_2, dev_attr)
struct ecram { int unused; };
struct legion_private {
    const struct model_config *conf;
    struct ecram ecram;
    struct fancurve fancurve;
    bool fancurve_valid;
    int current_powermode, fantable_powermode;
    bool fantable_fan1_valid, fantable_fan2_valid;
    struct fantable_ladder fantable_fan1, fantable_fan2;
};
struct device { struct legion_private *priv; };
struct kobject { struct device *dev; };
static struct device *kobj_to_dev(struct kobject *kobj) { return kobj->dev; }
static struct legion_private *dev_get_drvdata(struct device *dev) { return dev->priv; }
static ssize_t autopoint_show(struct device *dev, struct device_attribute *attr, char *buf) { return 0; }
static bool have_guid = true;
static bool wmi_has_guid(const char *guid) { return have_guid; }
static bool rlcn20_mux_supported(struct legion_private *priv) { return false; }
static bool legion_rapidcharge_is_supported(struct legion_private *priv) { return true; }
static bool legion_attribute_uses_cpu_wmi(const struct attribute *attr) { return false; }
static bool legion_attribute_uses_gpu_wmi(const struct attribute *attr) { return false; }
static int jycn_read_fancurve_levels(struct ecram *ecram, const struct model_config *model, struct fancurve *fancurve);
static ssize_t wmi_read_fancurve_custom(struct legion_private *priv, struct fancurve *curve) {
    if (priv->conf == &model_jycn)
        return jycn_read_fancurve_levels(&priv->ecram, priv->conf, curve);
    return -EIO;
}
static int power_mode, power_error, power_reads, smartfan_reads, thermal_reads, wmi_calls;
static unsigned long thermal_mode;
static int ac_supply = 1;
static int power_supply_is_system_supplied(void) { return ac_supply; }
static u8 last_payload[0x40];
static struct wmi_fantable_row firmware_rows[4];
static int failed_row = -1;
static int wmi_instance_count(const char *guid) { return 4; }
static int wmi_query_fantable_row(u8 index, struct wmi_fantable_row *row) {
    if (index == failed_row) return -EIO;
    *row = firmware_rows[index];
    return 0;
}
static ssize_t read_powermode(struct legion_private *priv, int *mode) {
    power_reads++;
    *mode = power_mode;
    return power_error;
}
static bool powerlimit_defaults_available(const struct legion_private *priv, enum OtherMethodFeature feature) { return false; }
static int wmi_exec_noarg_int(const char *guid, int instance, int method, unsigned long *mode) {
    if (method == WMI_METHOD_ID_ISSUPPORTOD) return -EIO;
    if (method == WMI_METHOD_ID_GETSMARTFANMODE) {
        smartfan_reads++;
        *mode = power_mode;
        return power_error;
    }
    assert(method == WMI_METHOD_ID_GETTHERMALMODE);
    thermal_reads++;
    *mode = thermal_mode;
    return power_error;
}
static int wmi_exec_arg(const char *guid, int instance, int method, u8 *data, size_t size) {
    assert(size <= sizeof(last_payload));
    memcpy(last_payload, data, size);
    wmi_calls++;
    return 0;
}
static int io_count, jycn_lock_err, jycn_locks, jycn_unlocks;
static u8 ec_space[0x10000];
static int jycn_ec_lock(bool *locked) {
    if (jycn_lock_err) { *locked = false; return jycn_lock_err; }
    *locked = true;
    jycn_locks++;
    return 0;
}
static void jycn_ec_unlock(bool locked) {
    if (locked) jycn_unlocks++;
}
static int ecram_read(struct ecram *ram, u16 offset) { io_count++; return ec_space[offset]; }
static void ecram_write(struct ecram *ram, u16 offset, u8 value) {
    if (ec_readonly) return;
    io_count++;
    ec_space[offset] = value;
}
"""
        )
        names = (
            "fancurve_init",
            "fancurve_attr_supported",
            "fancurve_set_size",
            "ec_read_fancurve_legion",
            "ec_read_fancurve_ideapad",
            "ec_read_fancurve_loq",
            "jycn_read_fancurve_levels",
            "jycn_write_fancurve_levels",
            "read_fancurve",
            "wmi_fancurve_speed_unit",
            "fancurve_write_allowed",
            "fantable_row_to_ladder",
            "fancurve_level_table_sanitize",
            "wmi_sfan_uses_thermal_mode",
            "wmi_fancurve_default_cap",
            "wmi_read_powermode",
            "read_fan_control_mode",
            "wmi_fancurve_mode",
            "fanfullspeed_write_allowed",
            "fantable_row_matches_mode",
            "fantable_mode_agnostic",
            "fantable_refresh",
            "sync_powermode_locked",
            "fantable_ensure",
            "wmi_write_fancurve_custom",
            "wmi_write_fancurve_defaults",
            "minifancurve_supported",
            "lockfancontroller_supported",
            "ec_read_minifancurve",
            "ec_write_minifancurve",
            "ec_read_lockfancontroller",
            "ec_write_lockfancontroller",
            "legion_hwmon_fancurve_is_visible",
            "legion_hwmon_sensor_is_visible",
            "legion_attribute_uses_wmi3_powerlimits",
            "legion_sysfs_is_visible",
            "fancurve_speed_unit_show",
        )
        functions = "\n".join(function(source, name) for name in names)
        point_attrs = re.findall(r"SENSOR_DEVICE_ATTR_2_RW\((\w+),\s*autopoint,\s*(\w+),\s*(\d+)\)", source)
        for name, field, index in point_attrs:
            code.append(
                f"static struct sensor_device_attribute_2 sensor_dev_attr_{name} = "
                f"{{{{{{0644}}, autopoint_show}}, {field}, {index}}};"
            )
        declared = {f"sensor_dev_attr_{name}" for name, _, _ in point_attrs}
        for name in sorted(set(re.findall(r"\bsensor_dev_attr_\w+", functions)) - declared):
            code.append(f"static struct sensor_device_attribute_2 {name} = {{{{{{0644}}, NULL}}, 0, 0}};")
        extra_attr_modes = {
            "dev_attr_winkey": "0644",
            "dev_attr_touchpad": "0644",
            "dev_attr_gsync": "0644",
            "dev_attr_igpumode": "0644",
            "dev_attr_notify_dgpu": "0200",
        }
        attr_names = set(re.findall(r"\bdev_attr_\w+", functions)) | set(extra_attr_modes)
        for name in sorted(attr_names):
            mode = extra_attr_modes.get(name, "0644")
            code.append("static struct device_attribute " + name + " = {{" + mode + "}, NULL};")
        code.append(functions)
        code.append("static struct sensor_device_attribute_2 *points[] = {")
        code.extend(f"&sensor_dev_attr_{name}," for name, _, _ in point_attrs)
        code.append("};")
        code.append(
            r"""
int main(void) {
    struct model_config conf = model_v0;
    struct legion_private priv = { .conf = &conf };
    struct device dev = { &priv };
    struct kobject kobj = { &dev };
    const enum access_method methods[] = {
        ACCESS_METHOD_EC, ACCESS_METHOD_EC2, ACCESS_METHOD_EC3,
        ACCESS_METHOD_WMI3, ACCESS_METHOD_NO_ACCESS
    };
    size_t cases = 0;
    for (size_t m = 0; m < sizeof(methods) / sizeof(methods[0]); m++) {
        conf.access_method_fancurve = methods[m];
        for (size_t p = 0; p < sizeof(points) / sizeof(points[0]); p++) {
            int id = points[p]->nr;
            bool expected = false;
            switch (methods[m]) {
            case ACCESS_METHOD_EC: expected = true; break;
            case ACCESS_METHOD_EC2:
                expected = id == FANCURVE_ATTR_PWM1 || id == FANCURVE_ATTR_PWM2 ||
                    id == FANCURVE_ATTR_CPU_TEMP || id == FANCURVE_ATTR_CPU_HYST ||
                    id == FANCURVE_ATTR_GPU_TEMP || id == FANCURVE_ATTR_GPU_HYST;
                break;
            case ACCESS_METHOD_EC3:
                expected = id != FANCURVE_ATTR_ACCEL && id != FANCURVE_ATTR_DECEL; break;
            case ACCESS_METHOD_WMI3: expected = id == FANCURVE_ATTR_PWM1; break;
            default: break;
            }
            if (id == FANCURVE_SIZE) expected = methods[m] != ACCESS_METHOD_NO_ACCESS;
            umode_t mode = expected ? points[p]->dev_attr.attr.mode : 0;
            if (id == FANCURVE_SIZE && methods[m] != ACCESS_METHOD_EC) mode &= ~0222;
            assert(legion_hwmon_fancurve_is_visible(&kobj, &points[p]->dev_attr.attr, 0) == mode);
            cases++;
        }
    }
    /* Poisoned stack memory must not leak into native curve PWM scaling. */
    for (size_t m = 0; m < 3; m++) {
        conf.access_method_fancurve = methods[m];
        const u16 maxima[] = {0, 5100};
        for (size_t r = 0; r < sizeof(maxima) / sizeof(maxima[0]); r++) {
            struct fancurve curve;
            memset(&curve, 0xff, sizeof(curve));
            conf.fan_max_rpm = maxima[r];
            assert(read_fancurve(&priv, &curve) == 0);
            assert(curve.max_rpm == maxima[r]);
            assert(curve.fan_speed_unit == FAN_SPEED_UNIT_RPM_HUNDRED);
            if (methods[m] == ACCESS_METHOD_EC2)
                assert(curve.points[MAXFANCURVESIZE - 1].speed1 == 0);
        }
    }
    io_count = 0;
    char unit[32];
    conf = model_r3cn;
    priv.conf = &model_r3cn;
    assert(conf.access_method_fancurve == ACCESS_METHOD_EC3);
    assert(conf.access_method_temperature == ACCESS_METHOD_WMI3);
    assert(conf.fanfullspeed_requires_custom_powermode);
    fancurve_speed_unit_show(&dev, NULL, unit);
    assert(strcmp(unit, "rpm\n") == 0);
    assert(!legion_sysfs_is_visible(&kobj, &dev_attr_fan1_level_rpm_table.attr, 0));
    conf = model_q8cn; /* Defaults support must not turn percentages into levels. */
    conf.has_fancurve_defaults = true;
    priv.conf = &conf;
    fancurve_speed_unit_show(&dev, NULL, unit);
    assert(strcmp(unit, "percent\n") == 0);
    assert(!legion_sysfs_is_visible(&kobj, &dev_attr_fan1_level_rpm_table.attr, 0));
    /* LPCN (82WM, EC 0x5507): WMB2 id 6 copies the bytes raw into EC
     * F9F0..F9F9 like KWCN, and a percent byte (50) hard-powered-off an
     * LPCN59WW unit, so the speeds are levels; the unit is not validated
     * by a hardware write yet, so every fan table write path is refused
     * unless allow_unvalidated_fancurve is set. */
    priv.conf = &model_lpcn;
    fancurve_speed_unit_show(&dev, NULL, unit);
    assert(strcmp(unit, "level\n") == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_fan1_level_rpm_table.attr, 0));
    assert(fancurve_write_allowed(&model_lpcn) == -EPERM);
    assert(fancurve_write_allowed(&model_kwcn) == 0);
    {
        struct fancurve percent_bytes = { .fan_speed_unit = FAN_SPEED_UNIT_LEVEL };
        int calls = wmi_calls;
        conf = model_lpcn;
        conf.has_fancurve_defaults = true;
        priv.conf = &conf;
        percent_bytes.points[0].speed1 = 50;
        assert(wmi_write_fancurve_defaults(&priv, LEGION_WMI_POWERMODE_CUSTOM) == -EPERM);
        assert(wmi_calls == calls);
        allow_unvalidated_fancurve = true;
        assert(fancurve_write_allowed(&model_lpcn) == 0);
        assert(wmi_write_fancurve_custom(&priv, &percent_bytes) == 0);
        assert(wmi_calls == calls + 1);
        /* A stale percent byte is clamped into the level range. */
        assert(last_payload[6] == MAX_FAN_LEVEL && last_payload[0x18] == MAXFANCURVESIZE);
        allow_unvalidated_fancurve = false;
        wmi_calls = calls;
        memset(last_payload, 0, sizeof(last_payload));
    }
    /* 82WS with LPCN47WW is the only LPCN machine with a validated level
     * write: the gate opens there and stays shut on any other product or BIOS. */
    dmi_fields[DMI_PRODUCT_NAME] = "82WS";
    dmi_fields[DMI_BIOS_VERSION] = "LPCN47WW";
    assert(fancurve_write_allowed(&model_lpcn) == 0);
    assert(fancurve_write_allowed(&model_m0cn) == -EPERM);
    dmi_fields[DMI_BIOS_VERSION] = "LPCN59WW";
    assert(fancurve_write_allowed(&model_lpcn) == -EPERM);
    dmi_fields[DMI_PRODUCT_NAME] = "82WM";
    dmi_fields[DMI_BIOS_VERSION] = "LPCN47WW";
    assert(fancurve_write_allowed(&model_lpcn) == -EPERM);
    priv.conf = &model_t2cn;
    assert(strcmp(priv.conf->acpi_paths[ACPI_PATH_CFG], "\\_SB.PCI0.LPC0.EC0.VPC0._CFG") == 0);
    fancurve_speed_unit_show(&dev, NULL, unit);
    assert(strcmp(unit, "level\n") == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_fan1_level_rpm_table.attr, 0));
    /* T4CN (83RW): shared levels and live-mode custom writes, but no
     * max-speed methods 3/4 or mapped target registers. Custom and default
     * writes are enabled without a T4CN-specific default-write gate. Legacy
     * battery and hybrid controls remain visible. Default resets
     * intentionally use the requested mode, and their new cap is
     * T4CN-specific. */
    priv.conf = &model_t4cn;
    assert(priv.conf->embedded_controller_id == 0x5509);
    assert(priv.conf->access_method_fancurve == ACCESS_METHOD_WMI3);
    assert(priv.conf->access_method_fanspeed == ACCESS_METHOD_WMI3);
    assert(priv.conf->access_method_temperature == ACCESS_METHOD_WMI3);
    assert(priv.conf->skip_fan_target && priv.conf->skip_fan_maxspeed);
    assert(!priv.conf->fancurve_write_unvalidated);
    assert(fancurve_write_allowed(priv.conf) == 0);
    assert(wmi_sfan_uses_thermal_mode(priv.conf));
    assert(!minifancurve_supported(priv.conf) && !lockfancontroller_supported(priv.conf));
    assert(strcmp(priv.conf->acpi_paths[ACPI_PATH_STA], "\\_SB.PC00.LPCB.EC0.VPC0._STA") == 0);
    assert(strcmp(priv.conf->acpi_paths[ACPI_PATH_CFG], "\\_SB.PC00.LPCB.EC0.VPC0._CFG") == 0);
    assert(strcmp(priv.conf->acpi_paths[ACPI_PATH_READ_RAPIDCHARGE], "\\_SB.PC00.LPCB.EC0.VPC0.GBMD") == 0);
    assert(strcmp(priv.conf->acpi_paths[ACPI_PATH_WRITE_RAPIDCHARGE], "\\_SB.PC00.LPCB.EC0.VPC0.SBMC") == 0);
    assert(legion_hwmon_sensor_is_visible(&kobj, &sensor_dev_attr_temp3_input.dev_attr.attr, 0) == 0);
    assert(legion_hwmon_sensor_is_visible(&kobj, &sensor_dev_attr_fan1_target.dev_attr.attr, 0) == 0);
    assert(legion_hwmon_sensor_is_visible(&kobj, &sensor_dev_attr_fan2_target.dev_attr.attr, 0) == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_fan_maxspeed.attr, 0) == 0);
    assert(priv.conf->skip_oc_controls);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_powermode.attr, 0) == 0644);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_rapidcharge.attr, 0) == 0644);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_fan_fullspeed.attr, 0) == 0644);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_battery_conservation.attr, 0) == 0644);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_winkey.attr, 0) == 0644);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_touchpad.attr, 0) == 0644);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_gsync.attr, 0) == 0644);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_igpumode.attr, 0) == 0644);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_notify_dgpu.attr, 0) == 0200);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_overdrive.attr, 0) == 0644);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_cpu_oc.attr, 0) == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_gpu_oc.attr, 0) == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_cpu_longterm_powerlimit.attr, 0) == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_gpu_ppab_powerlimit.attr, 0) == 0);
    fancurve_speed_unit_show(&dev, NULL, unit);
    assert(strcmp(unit, "level\n") == 0);
    assert(wmi_fancurve_default_cap(LEGION_WMI_POWERMODE_LOW_POWER) == 5);
    assert(wmi_fancurve_default_cap(LEGION_WMI_POWERMODE_BALANCED) == 7);
    assert(wmi_fancurve_default_cap(LEGION_WMI_POWERMODE_PERFORMANCE) == 9);
    assert(wmi_fancurve_default_cap(LEGION_WMI_POWERMODE_CUSTOM) == 10);
    assert(wmi_fancurve_default_cap(LEGION_WMI_POWERMODE_MAX_POWER) == 10);
    {
        int calls = wmi_calls;
        size_t i;
        struct fancurve requested = { .fan_speed_unit = FAN_SPEED_UNIT_LEVEL };

        for (i = 0; i < MAXFANCURVESIZE; i++)
            requested.points[i].speed1 = i + 1;
        power_mode = LEGION_WMI_POWERMODE_CUSTOM;
        thermal_mode = LEGION_WMI_POWERMODE_CUSTOM;
        assert(wmi_write_fancurve_custom(&priv, &requested) == 0);
        assert(wmi_calls == calls + 1 && last_payload[0] == LEGION_WMI_POWERMODE_CUSTOM);
        for (i = 0; i < MAXFANCURVESIZE; i++)
            assert(last_payload[6 + 2 * i] == i + 1);
        wmi_calls = calls;
        memset(last_payload, 0, sizeof(last_payload));

        allow_unvalidated_fancurve = false;
        assert(wmi_write_fancurve_defaults(&priv, LEGION_WMI_POWERMODE_BALANCED) == 0);
        assert(wmi_calls == calls + 1 && last_payload[0] == LEGION_WMI_POWERMODE_BALANCED);
        for (i = 0; i < MAXFANCURVESIZE; i++)
            assert(last_payload[6 + 2 * i] == (i < 7 ? i + 1 : 7));
        wmi_calls = calls;
        memset(last_payload, 0, sizeof(last_payload));

        /* T2CN and T3CN share model_t2cn and retain their previous generic
         * defaults rather than inheriting the T4CN-specific cap. */
        priv.conf = &model_t2cn;
        assert(wmi_write_fancurve_defaults(&priv, LEGION_WMI_POWERMODE_BALANCED) == 0);
        assert(wmi_calls == calls + 1 && last_payload[0] == LEGION_WMI_POWERMODE_BALANCED);
        for (i = 0; i < MAXFANCURVESIZE; i++)
            assert(last_payload[6 + 2 * i] == i + 1);
        wmi_calls = calls;
        memset(last_payload, 0, sizeof(last_payload));
    }
    priv.conf = &model_nscn_83fd; /* Same GFAN/SFAN level table as T2CN (#617). */
    fancurve_speed_unit_show(&dev, NULL, unit);
    assert(strcmp(unit, "level\n") == 0);
    assert(priv.conf->access_method_fancurve == ACCESS_METHOD_WMI3);
    assert(wmi_sfan_uses_thermal_mode(priv.conf) && !wmi_sfan_uses_thermal_mode(&model_nscn));
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_fan1_level_rpm_table.attr, 0));
    /* R8CN (LOQ 15AHP10 83JG, EC 0x5508, #650): R8CN25WW DSDT confirms the
     * same WMAB 5/6 -> GFAN/SFAN + WQA7/SFTW level table as T2CN, PCI0.LPC0
     * VPC0 paths (including GBMD/SBMC), EFAN @0xFEEC2F00, and no IC sensor,
     * minifancurve, controller-lock, fan_maxspeed, Y-logo or IO-port light. */
    priv.conf = &model_r8cn;
    assert(priv.conf->access_method_fancurve == ACCESS_METHOD_WMI3);
    assert(priv.conf->access_method_fanfullspeed == ACCESS_METHOD_WMI3);
    assert(priv.conf->fanfullspeed_requires_custom_powermode);
    assert(priv.conf->wmi_fancurve_speed_only);
    assert(wmi_sfan_uses_thermal_mode(priv.conf));
    assert(!minifancurve_supported(priv.conf) && !lockfancontroller_supported(priv.conf));
    assert(priv.conf->skip_ylogo_light && priv.conf->skip_ioport_light);
    assert(priv.conf->ramio_physical_start == 0xFEEC2F00);
    assert(strcmp(priv.conf->acpi_paths[ACPI_PATH_CFG], "\\_SB.PCI0.LPC0.EC0.VPC0._CFG") == 0);
    assert(strcmp(priv.conf->acpi_paths[ACPI_PATH_READ_RAPIDCHARGE], "\\_SB.PCI0.LPC0.EC0.VPC0.GBMD") == 0);
    assert(strcmp(priv.conf->acpi_paths[ACPI_PATH_WRITE_RAPIDCHARGE], "\\_SB.PCI0.LPC0.EC0.VPC0.SBMC") == 0);
    fancurve_speed_unit_show(&dev, NULL, unit);
    assert(strcmp(unit, "level\n") == 0);
    assert(fancurve_write_allowed(priv.conf) == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_fan1_level_rpm_table.attr, 0));
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_fan2_level_rpm_table.attr, 0));
    assert(priv.conf->access_method_temperature == ACCESS_METHOD_WMI3);
    assert(legion_hwmon_sensor_is_visible(&kobj, &sensor_dev_attr_temp2_input.dev_attr.attr, 0));
    assert(legion_hwmon_sensor_is_visible(&kobj, &sensor_dev_attr_temp3_input.dev_attr.attr, 0) == 0);
    assert(legion_hwmon_sensor_is_visible(&kobj, &sensor_dev_attr_fan1_input.dev_attr.attr, 0));
    assert(legion_hwmon_sensor_is_visible(&kobj, &sensor_dev_attr_fan2_input.dev_attr.attr, 0));
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_fan_maxspeed.attr, 0) == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_cpu_temperature_limit.attr, 0) == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_fan_fullspeed.attr, 0));
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_rapidcharge.attr, 0));
    /* N0CN (Legion Pro 5 16IRX9 83DF, EC 0x5507, #497): 83DF DSDT confirms
     * WMAB 5/6 -> F9F0..F9F9 + NCMD(0x8C) level table, WQA3 ladders,
     * PC00.LPCB VPC0 paths, ERAX @0xFE0B0400 EC sensor map, and WMI3
     * fan_fullspeed / power limits. A level write was confirmed on N0CN32WW
     * hardware, so writes are not gated. */
    priv.conf = &model_n0cn;
    assert(priv.conf->registers == &ec_register_offsets_n0cn);
    assert(priv.conf->registers->EXT_FAN1_RPM_LSB == 0xC406);
    assert(priv.conf->registers->EXT_FAN2_RPM_LSB == 0xC4FE);
    assert(priv.conf->registers->EXT_CPU_TEMP_INPUT == 0xC4B0);
    assert(priv.conf->registers->EXT_GPU_TEMP_INPUT == 0xC4B4);
    assert(priv.conf->ec_fanspeed_unit_100rpm && priv.conf->ec_powermode_mask == 0x0F);
    assert(priv.conf->access_method_fancurve == ACCESS_METHOD_WMI3);
    assert(priv.conf->access_method_fanfullspeed == ACCESS_METHOD_WMI3);
    assert(priv.conf->access_method_powerlimits == ACCESS_METHOD_WMI3);
    assert(priv.conf->fanfullspeed_requires_custom_powermode);
    assert(priv.conf->wmi_fancurve_speed_only && priv.conf->has_fancurve_defaults);
    assert(priv.conf->leave_gamezone_wmi_unbound);
    assert(!wmi_sfan_uses_thermal_mode(priv.conf));
    assert(!minifancurve_supported(priv.conf) && !lockfancontroller_supported(priv.conf));
    assert(!priv.conf->skip_ylogo_light && priv.conf->skip_ioport_light);
    assert(priv.conf->ramio_physical_start == 0xFE0B0400 && priv.conf->ramio_size == 0x300);
    assert(strcmp(priv.conf->acpi_paths[ACPI_PATH_CFG], "\\_SB.PC00.LPCB.EC0.VPC0._CFG") == 0);
    assert(strcmp(priv.conf->acpi_paths[ACPI_PATH_READ_RAPIDCHARGE], "\\_SB.PC00.LPCB.EC0.VPC0.GBMD") == 0);
    assert(strcmp(priv.conf->acpi_paths[ACPI_PATH_WRITE_RAPIDCHARGE], "\\_SB.PC00.LPCB.EC0.VPC0.SBMC") == 0);
    assert(strcmp(priv.conf->acpi_paths[ACPI_PATH_READ_FNLOCK], "\\_SB.PC00.LPCB.EC0.VPC0.HALS") == 0);
    assert(strcmp(priv.conf->acpi_paths[ACPI_PATH_WRITE_FNLOCK], "\\_SB.PC00.LPCB.EC0.VPC0.SALS") == 0);
    fancurve_speed_unit_show(&dev, NULL, unit);
    assert(strcmp(unit, "level\n") == 0);
    assert(!priv.conf->fancurve_write_unvalidated);
    assert(fancurve_write_allowed(priv.conf) == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_fan1_level_rpm_table.attr, 0));
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_fan2_level_rpm_table.attr, 0));
    assert(legion_hwmon_sensor_is_visible(&kobj, &sensor_dev_attr_temp2_input.dev_attr.attr, 0));
    assert(legion_hwmon_sensor_is_visible(&kobj, &sensor_dev_attr_temp3_input.dev_attr.attr, 0) == 0);
    assert(legion_hwmon_sensor_is_visible(&kobj, &sensor_dev_attr_fan1_input.dev_attr.attr, 0));
    assert(legion_hwmon_sensor_is_visible(&kobj, &sensor_dev_attr_fan2_input.dev_attr.attr, 0));
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_fan_maxspeed.attr, 0) == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_cpu_oc.attr, 0) == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_gpu_oc.attr, 0) == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_cpu_temperature_limit.attr, 0));
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_fan_fullspeed.attr, 0));
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_rapidcharge.attr, 0));
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_fn_lock.attr, 0));
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_flip_to_start.attr, 0));
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_instant_boot_ac.attr, 0));
    priv.conf = &model_m3cn_8227; /* Level calibration does not require default-reset support. */
    fancurve_speed_unit_show(&dev, NULL, unit);
    assert(strcmp(unit, "level\n") == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_fan1_level_rpm_table.attr, 0));
    assert(legion_hwmon_fancurve_is_visible(&kobj, &sensor_dev_attr_auto_points_size.dev_attr.attr, 0) == 0444);
    have_guid = false;
    assert(!legion_sysfs_is_visible(&kobj, &dev_attr_fan1_level_rpm_table.attr, 0));
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_fancurve_speed_unit.attr, 0));

    /* SMCN is the AMD twin of Q7CN (#624): its Fan_Set_Table also takes
     * levels 1..10 with no range check, so a percent-unit fallback writes
     * out-of-range levels to the EC and wedges it (whole-laptop crash).
     * The unit selector must resolve it to levels. */
    have_guid = true;
    priv.conf = &model_smcn;
    fancurve_speed_unit_show(&dev, NULL, unit);
    assert(strcmp(unit, "level\n") == 0);
    assert(priv.conf->access_method_fancurve == ACCESS_METHOD_WMI3);
    assert(!wmi_sfan_uses_thermal_mode(priv.conf));
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_fan1_level_rpm_table.attr, 0));

    /* UACN (Legion 7 15ASH11 83V9, EC 0x5508, #657): the UACN23WW DSDT has
     * the same WMAB 5/6 level table (F9F0..F9F9 + LECR(0xD0,1,1,2), no
     * range check, mode byte ignored), so the unit selector must resolve
     * it to levels. The laptop has no discrete GPU: the GPU temperature
     * and every power-limit attribute stay hidden, and so do instant boot
     * and flip to start, which this firmware does not back the way the
     * driver drives them. Both fans and the CPU temperature stay. */
    priv.conf = &model_uacn;
    assert(priv.conf->access_method_fancurve == ACCESS_METHOD_WMI3);
    assert(priv.conf->access_method_fanfullspeed == ACCESS_METHOD_WMI3);
    assert(priv.conf->fanfullspeed_requires_custom_powermode);
    assert(priv.conf->wmi_fancurve_speed_only);
    assert(!wmi_sfan_uses_thermal_mode(priv.conf));
    assert(!minifancurve_supported(priv.conf) && !lockfancontroller_supported(priv.conf));
    fancurve_speed_unit_show(&dev, NULL, unit);
    assert(strcmp(unit, "level\n") == 0);
    assert(fancurve_write_allowed(priv.conf) == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_fan1_level_rpm_table.attr, 0));
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_fan2_level_rpm_table.attr, 0));
    assert(legion_hwmon_sensor_is_visible(&kobj, &sensor_dev_attr_temp2_input.dev_attr.attr, 0) == 0);
    assert(legion_hwmon_sensor_is_visible(&kobj, &sensor_dev_attr_temp2_label.dev_attr.attr, 0) == 0);
    assert(legion_hwmon_sensor_is_visible(&kobj, &sensor_dev_attr_temp3_input.dev_attr.attr, 0) == 0);
    assert(legion_hwmon_sensor_is_visible(&kobj, &sensor_dev_attr_fan1_input.dev_attr.attr, 0));
    assert(legion_hwmon_sensor_is_visible(&kobj, &sensor_dev_attr_fan2_input.dev_attr.attr, 0));
    assert(legion_hwmon_sensor_is_visible(&kobj, &sensor_dev_attr_fan3_input.dev_attr.attr, 0) == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_cpu_temperature_limit.attr, 0) == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_cpu_l1_tau.attr, 0) == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_gpu_power_target_offset.attr, 0) == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_cpu_longterm_powerlimit.attr, 0) == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_gpu_ctgp_powerlimit.attr, 0) == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_instant_boot_ac.attr, 0) == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_flip_to_start.attr, 0) == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_fan_maxspeed.attr, 0) == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_fan_fullspeed.attr, 0));
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_powermode.attr, 0));
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_rapidcharge.attr, 0));

    /* TPCN (Legion 7 16AGP11 83Q8, EC 0x5508, BIOS TPCN29WW): same WMAB
     * 5/6 level table (F9F0..F9F9 + LECR(0xD0,1,1,2)) as SMCN/UACN, with
     * discrete GPU temperature enabled, instant boot enabled, bogus raw
     * EC fan1_target hidden, and GameZone left to lenovo_wmi_gamezone. */
    priv.conf = &model_tpcn;
    assert(priv.conf->check_embedded_controller_id && priv.conf->embedded_controller_id == 0x5508);
    assert(priv.conf->access_method_fancurve == ACCESS_METHOD_WMI3);
    assert(priv.conf->access_method_fanfullspeed == ACCESS_METHOD_WMI3);
    assert(priv.conf->fanfullspeed_requires_custom_powermode);
    assert(priv.conf->wmi_fancurve_speed_only);
    assert(priv.conf->skip_fan_target);
    assert(priv.conf->leave_gamezone_wmi_unbound);
    assert(!wmi_sfan_uses_thermal_mode(priv.conf));
    assert(!minifancurve_supported(priv.conf) && !lockfancontroller_supported(priv.conf));
    fancurve_speed_unit_show(&dev, NULL, unit);
    assert(strcmp(unit, "level\n") == 0);
    assert(fancurve_write_allowed(priv.conf) == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_fan1_level_rpm_table.attr, 0));
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_fan2_level_rpm_table.attr, 0));
    assert(legion_hwmon_sensor_is_visible(&kobj, &sensor_dev_attr_temp2_input.dev_attr.attr, 0));
    assert(legion_hwmon_sensor_is_visible(&kobj, &sensor_dev_attr_temp3_input.dev_attr.attr, 0) == 0);
    assert(legion_hwmon_sensor_is_visible(&kobj, &sensor_dev_attr_fan1_input.dev_attr.attr, 0));
    assert(legion_hwmon_sensor_is_visible(&kobj, &sensor_dev_attr_fan2_input.dev_attr.attr, 0));
    assert(legion_hwmon_sensor_is_visible(&kobj, &sensor_dev_attr_fan3_input.dev_attr.attr, 0) == 0);
    assert(legion_hwmon_sensor_is_visible(&kobj, &sensor_dev_attr_fan1_target.dev_attr.attr, 0) == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_cpu_temperature_limit.attr, 0) == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_cpu_longterm_powerlimit.attr, 0) == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_instant_boot_ac.attr, 0));
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_flip_to_start.attr, 0) == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_fan_maxspeed.attr, 0) == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_fan_fullspeed.attr, 0));
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_powermode.attr, 0));
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_rapidcharge.attr, 0));

    /* Only UACN hides the GPU temperature. */
    priv.conf = &model_smcn;
    assert(legion_hwmon_sensor_is_visible(&kobj, &sensor_dev_attr_temp2_input.dev_attr.attr, 0));
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_cpu_temperature_limit.attr, 0));

    /* M2CN (82YA, EC 0x8227) is the Intel twin of M3CN_8227 (#584): the same
     * EC and the same WMI3 Fan_Set_Table, which takes levels 1..10 with no
     * range check. A percent-unit fallback therefore writes out-of-range
     * values to the EC - observed as AE_AML_PACKAGE_LIMIT with the value left
     * behind in the table - so the unit selector must resolve it to levels. */
    priv.conf = &model_m2cn;
    assert(priv.conf->access_method_fancurve == ACCESS_METHOD_WMI3);
    assert(!wmi_sfan_uses_thermal_mode(priv.conf));
    fancurve_speed_unit_show(&dev, NULL, unit);
    assert(strcmp(unit, "level\n") == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_fan1_level_rpm_table.attr, 0));

    /* M0CN (Legion Slim 7 16IRH8 82Y3, EC 0x5507, #637): the firmware
     * default table reads 1..8,8,8 (levels), and the percent fallback left
     * 14 and 16 in the EC table after pwm 38/43 writes. Same EC as LPCN,
     * whose percent bytes hard-powered-off a unit: levels, speed-only,
     * no EC minifancurve/lockfancontroller, and writes refused until a
     * level write is validated on hardware. */
    priv.conf = &model_m0cn;
    assert(priv.conf->access_method_fancurve == ACCESS_METHOD_WMI3);
    assert(priv.conf->wmi_fancurve_speed_only);
    assert(!priv.conf->has_minifancurve && priv.conf->skip_lockfancontroller);
    assert(!wmi_sfan_uses_thermal_mode(priv.conf));
    fancurve_speed_unit_show(&dev, NULL, unit);
    assert(strcmp(unit, "level\n") == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_fan1_level_rpm_table.attr, 0));
    assert(fancurve_write_allowed(&model_m0cn) == -EPERM);
    {
        struct fancurve stale = { .fan_speed_unit = FAN_SPEED_UNIT_LEVEL };
        int calls = wmi_calls;
        size_t i;

        for (i = 0; i < MAXFANCURVESIZE; i++)
            stale.points[i].speed1 = i < 8 ? i + 1 : 8;
        stale.points[1].speed1 = 14; /* left behind by the percent unit */
        stale.points[2].speed1 = 16;
        allow_unvalidated_fancurve = true;
        assert(wmi_write_fancurve_custom(&priv, &stale) == 0);
        assert(wmi_calls == calls + 1);
        /* FSTM stays 0 like LPCN; stale percent bytes clamp into 1..10. */
        assert(last_payload[0] == 0);
        assert(last_payload[0x08] == MAX_FAN_LEVEL && last_payload[0x0A] == MAX_FAN_LEVEL);
        for (i = 0; i < MAXFANCURVESIZE; i++)
            assert(last_payload[0x06 + 2 * i] >= 1 && last_payload[0x06 + 2 * i] <= MAX_FAN_LEVEL);
        allow_unvalidated_fancurve = false;
        wmi_calls = calls;
        memset(last_payload, 0, sizeof(last_payload));
    }

    /* SUCN (LOQ 15ARP10E 83S0, EC 0x5508, #666): the SUCN15WW DSDT has
     * WMAB 5/6 -> F9F0..F9F9 + LECR(0xD0) like N0CN (FSTM ignored, no
     * extreme-mode drop), not the R8CN GFAN/SFAN path. A config copied
     * from model_r8cn fell back to percent (pwm 2 5 7 ... for levels
     * 1 2 3 ...), so the unit must be level; PCI0.LPC0 VPC0 paths, ERAX
     * @0xFEEC2400 and a firmware-only keyboard backlight. A level write
     * (point 8 -> level 9, read back from the EC) was confirmed on SUCN15WW
     * hardware, so writes are not gated. */
    priv.conf = &model_sucn;
    assert(priv.conf->embedded_controller_id == 0x5508);
    assert(priv.conf->access_method_fancurve == ACCESS_METHOD_WMI3);
    assert(priv.conf->access_method_keyboard == ACCESS_METHOD_NO_ACCESS);
    assert(priv.conf->access_method_fanfullspeed == ACCESS_METHOD_WMI3);
    assert(priv.conf->fanfullspeed_requires_custom_powermode);
    assert(priv.conf->wmi_fancurve_speed_only && priv.conf->has_fancurve_defaults);
    assert(!wmi_sfan_uses_thermal_mode(priv.conf));
    assert(!minifancurve_supported(priv.conf) && !lockfancontroller_supported(priv.conf));
    assert(priv.conf->skip_ic_temp && priv.conf->skip_oc_controls && priv.conf->skip_fan_maxspeed);
    assert(priv.conf->skip_ylogo_light && priv.conf->skip_ioport_light);
    assert(priv.conf->ramio_physical_start == 0xFEEC2400 && priv.conf->ramio_size == 0x300);
    assert(strcmp(priv.conf->acpi_paths[ACPI_PATH_CFG], "\\_SB.PCI0.LPC0.EC0.VPC0._CFG") == 0);
    assert(strcmp(priv.conf->acpi_paths[ACPI_PATH_READ_RAPIDCHARGE], "\\_SB.PCI0.LPC0.EC0.VPC0.GBMD") == 0);
    assert(strcmp(priv.conf->acpi_paths[ACPI_PATH_WRITE_RAPIDCHARGE], "\\_SB.PCI0.LPC0.EC0.VPC0.SBMC") == 0);
    fancurve_speed_unit_show(&dev, NULL, unit);
    assert(strcmp(unit, "level\n") == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_fan1_level_rpm_table.attr, 0));
    assert(!priv.conf->fancurve_write_unvalidated);
    assert(fancurve_write_allowed(&model_sucn) == 0);
    {
        struct fancurve tested = { .fan_speed_unit = FAN_SPEED_UNIT_LEVEL };
        int calls = wmi_calls;
        size_t i;

        /* The #666 hardware test: factory 1..8,8,8 with point 8 raised to 9. */
        for (i = 0; i < MAXFANCURVESIZE; i++)
            tested.points[i].speed1 = i < 8 ? i + 1 : 8;
        tested.points[7].speed1 = 9;
        assert(wmi_write_fancurve_custom(&priv, &tested) == 0);
        assert(wmi_calls == calls + 1);
        /* FSTM stays 0 (WMAB 6 ignores it); the levels go out as is. */
        assert(last_payload[0] == 0);
        for (i = 0; i < MAXFANCURVESIZE; i++)
            assert(last_payload[0x06 + 2 * i] == tested.points[i].speed1);
        wmi_calls = calls;
        memset(last_payload, 0, sizeof(last_payload));
    }

    /* M1CN (82Y4, AMD twin of M0CN, EC 0x5507, #599) and NRCN (Legion Slim 5
     * 16AHP9 83DH, EC 0x8227, #516; default table 1 2 3 5 6 7 8 9 10 10):
     * levels, speed-only, no v0 EC minifancurve/lockfancontroller bytes, and
     * writes refused until a level write is validated on hardware. */
    {
        const struct model_config *level_models[] = { &model_m1cn, &model_nrcn };
        size_t m;

        for (m = 0; m < sizeof(level_models) / sizeof(level_models[0]); m++) {
            priv.conf = level_models[m];
            assert(priv.conf->access_method_fancurve == ACCESS_METHOD_WMI3);
            assert(priv.conf->wmi_fancurve_speed_only);
            assert(!priv.conf->has_minifancurve && priv.conf->skip_lockfancontroller);
            assert(!minifancurve_supported(priv.conf) && !lockfancontroller_supported(priv.conf));
            fancurve_speed_unit_show(&dev, NULL, unit);
            assert(strcmp(unit, "level\n") == 0);
            assert(fancurve_write_allowed(priv.conf) == -EPERM);
        }
    }

    /* NMCN (Legion 5 16IRX9 / Legion Y7000P IRX9 83DG, EC 0x5507, #676) uses
     * the WMI3 level fan table like LPCN instead of the removed EC4 direct-EC
     * layout, hides the unmapped v0 lockfancontroller byte (0xC4AB), and
     * points VPC0 _STA/_CFG/GBMD/SBMC at \_SB.PC00.LPCB.EC0.VPC0. Its v0 fan
     * target bytes read 0x01 at all fan speeds (#692), so fan target
     * attributes are hidden too. */
    priv.conf = &model_nmcn;
    assert(priv.conf->access_method_fancurve == ACCESS_METHOD_WMI3);
    assert(priv.conf->access_method_fanfullspeed == ACCESS_METHOD_WMI3);
    assert(priv.conf->wmi_fancurve_speed_only);
    assert(!priv.conf->has_minifancurve && priv.conf->skip_lockfancontroller);
    assert(priv.conf->skip_fan_target);
    assert(!minifancurve_supported(priv.conf) && !lockfancontroller_supported(priv.conf));
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_lockfancontroller.attr, 0) == 0);
    assert(legion_hwmon_sensor_is_visible(&kobj, &sensor_dev_attr_fan1_target.dev_attr.attr, 0) == 0);
    assert(legion_hwmon_sensor_is_visible(&kobj, &sensor_dev_attr_fan2_target.dev_attr.attr, 0) == 0);
    assert(strcmp(priv.conf->acpi_paths[ACPI_PATH_STA], "\\_SB.PC00.LPCB.EC0.VPC0._STA") == 0);
    assert(strcmp(priv.conf->acpi_paths[ACPI_PATH_CFG], "\\_SB.PC00.LPCB.EC0.VPC0._CFG") == 0);
    assert(strcmp(priv.conf->acpi_paths[ACPI_PATH_READ_RAPIDCHARGE], "\\_SB.PC00.LPCB.EC0.VPC0.GBMD") == 0);
    assert(strcmp(priv.conf->acpi_paths[ACPI_PATH_WRITE_RAPIDCHARGE], "\\_SB.PC00.LPCB.EC0.VPC0.SBMC") == 0);
    fancurve_speed_unit_show(&dev, NULL, unit);
    assert(strcmp(unit, "level\n") == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_fan1_level_rpm_table.attr, 0));

    /* Q8CN (LOQ 15IAX9E 83LK): WMAB 6 copies the bytes unchecked into
     * F9F0..F9F9, so the speeds are levels; confirmed on Q8CN22WW. */
    priv.conf = &model_q8cn;
    assert(priv.conf->wmi_fancurve_speed_only);
    fancurve_speed_unit_show(&dev, NULL, unit);
    assert(strcmp(unit, "level\n") == 0);
    assert(fancurve_write_allowed(priv.conf) == 0);

    /* QNCN (Legion 5 15IRX10 83LY, EC 0x5508, #491): the QNCN38WW DSDT has
     * the same WMAB 5/6 level table as S2CN/S9CN (F9F0..F9F9 +
     * LECR(0xD0,1,1,2), no temperature fields, no range check), so the
     * unit selector must resolve it to levels or a percent-unit write
     * would reach the EC raw; the write ignores the mode byte, so no
     * SFAN thermal-mode quirk applies. */
    priv.conf = &model_qncn;
    assert(priv.conf->access_method_fancurve == ACCESS_METHOD_WMI3);
    assert(!wmi_sfan_uses_thermal_mode(priv.conf));
    fancurve_speed_unit_show(&dev, NULL, unit);
    assert(strcmp(unit, "level\n") == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_fan1_level_rpm_table.attr, 0));

    /* S9CN (Legion Y7000P IRX10 83NN, EC 0x5508, #506): the S9CN19WW DSDT has
     * the same WMAB 5/6 level table (F9F0..F9F9 + LECR(0xD0,1,1,2), no
     * range check, mode byte ignored), so the unit selector must resolve
     * it to levels or a percent-unit write would reach the EC raw. */
    priv.conf = &model_s9cn;
    assert(priv.conf->access_method_fancurve == ACCESS_METHOD_WMI3);
    assert(priv.conf->wmi_fancurve_speed_only);
    assert(!wmi_sfan_uses_thermal_mode(priv.conf));
    fancurve_speed_unit_show(&dev, NULL, unit);
    assert(strcmp(unit, "level\n") == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_fan1_level_rpm_table.attr, 0));

    /* RYCN (Legion 5 15AKP10 83F1, EC 0x5508, #416): the RYCN28WW DSDT has
     * the same WMAB 5/6 level table (F9F0..F9F9 + LECR(0xD0,1,1,2), no
     * range check, mode byte ignored), so the unit selector must resolve
     * it to levels (the SMCN hang precedent). */
    priv.conf = &model_rycn;
    assert(priv.conf->access_method_fancurve == ACCESS_METHOD_WMI3);
    assert(priv.conf->wmi_fancurve_speed_only);
    assert(!wmi_sfan_uses_thermal_mode(priv.conf));
    fancurve_speed_unit_show(&dev, NULL, unit);
    assert(strcmp(unit, "level\n") == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_fan1_level_rpm_table.attr, 0));

    /* EGCN (IdeaPad Gaming 3 15IMH05 81Y4, EC 0x8227, #257): ERAX @0xFF00D400
     * exposes FANS/FA2S (100 RPM), CPUT/GPUT and SPMO (0xC41D bits 0-3). No
     * Fan Method / Other Method / KBBACKLIGHT WMI GUIDs exist and no custom
     * power mode exists, so fan_fullspeed, fan_maxspeed and IC/target/OC/lock
     * controls stay hidden. Hardware testing on EGCN34WW/EGCN41WW validated
     * fan_unlock (cached state, WMAA 0x14 stays 0) and the IdeaPad 8-point EC2
     * fan table layout; EC2 writes on EGCN41WW are overwritten back to stock
     * by the EC, so writes stay gated behind allow_unvalidated_fancurve. */
    priv.conf = &model_egcn;
    assert(priv.conf->registers == &ec_register_offsets_egcn);
    assert(priv.conf->embedded_controller_id == 0x8227);
    assert(priv.conf->access_method_powermode == ACCESS_METHOD_WMI);
    assert(!priv.conf->has_custom_powermode && !priv.conf->has_extreme_powermode);
    assert(priv.conf->access_method_fanspeed == ACCESS_METHOD_WMI);
    assert(priv.conf->access_method_temperature == ACCESS_METHOD_ACPI);
    assert(priv.conf->access_method_fancurve == ACCESS_METHOD_EC2);
    assert(priv.conf->fancurve_write_unvalidated);
    assert(priv.conf->registers->EXT_CPU_TEMP == 0xC550);
    assert(priv.conf->registers->EXT_CPU_TEMP_HYST == 0xC590);
    assert(priv.conf->registers->EXT_FAN1_BASE == 0xC5A0);
    assert(priv.conf->registers->EXT_FAN2_BASE == 0xC5A8);
    assert(priv.conf->registers->EXT_FAN_CUR_POINT == 0xC5B6);
    assert(priv.conf->registers->EXT_GPU_TEMP == 0xC5C0);
    assert(priv.conf->registers->EXT_GPU_TEMP_HYST == 0xC5D0);
    assert(fancurve_write_allowed(priv.conf) == -EPERM);
    assert(priv.conf->access_method_fanfullspeed == ACCESS_METHOD_NO_ACCESS);
    assert(priv.conf->access_method_keyboard == ACCESS_METHOD_NO_ACCESS);
    assert(priv.conf->ec_fanspeed_unit_100rpm && priv.conf->ec_powermode_mask == 0x0F);
    assert((priv.conf->validated_temp_registers & (TEMP_REGISTER_CPU | TEMP_REGISTER_GPU)) ==
           (TEMP_REGISTER_CPU | TEMP_REGISTER_GPU));
    assert(priv.conf->ramio_physical_start == 0xFF00D400);
    assert(priv.conf->leave_gamezone_wmi_unbound);
    assert(priv.conf->has_fan_unlock && !priv.conf->has_fan_unlock_readback);
    assert(priv.conf->has_fn_lock);
    assert(legion_hwmon_sensor_is_visible(&kobj, &sensor_dev_attr_fan1_input.dev_attr.attr, 0));
    assert(legion_hwmon_sensor_is_visible(&kobj, &sensor_dev_attr_fan2_input.dev_attr.attr, 0));
    assert(legion_hwmon_sensor_is_visible(&kobj, &sensor_dev_attr_fan1_target.dev_attr.attr, 0) == 0);
    assert(legion_hwmon_sensor_is_visible(&kobj, &sensor_dev_attr_temp3_input.dev_attr.attr, 0) == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_powermode.attr, 0));
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_fan_fullspeed.attr, 0) == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_fan_maxspeed.attr, 0) == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_fan_unlock.attr, 0));
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_lockfancontroller.attr, 0) == 0);

    /* NCCN (Yoga Pro 7 14AHP9 83E3, EC 0x5571, #630): the firmware publishes
     * only CPU/GPU temperatures in EC RAM - no fan RPM, fan table or power
     * mode interface exists, so the matching attributes must stay hidden. */
    priv.conf = &model_nccn;
    assert(priv.conf->access_method_temperature == ACCESS_METHOD_EC);
    assert(priv.conf->access_method_fanspeed == ACCESS_METHOD_NO_ACCESS);
    assert(priv.conf->access_method_fancurve == ACCESS_METHOD_NO_ACCESS);
    assert(priv.conf->access_method_powermode == ACCESS_METHOD_NO_ACCESS);
    assert(priv.conf->access_method_keyboard == ACCESS_METHOD_NO_ACCESS);
    assert((priv.conf->validated_temp_registers & (TEMP_REGISTER_CPU | TEMP_REGISTER_GPU)) ==
           (TEMP_REGISTER_CPU | TEMP_REGISTER_GPU));
    assert(legion_hwmon_sensor_is_visible(&kobj, &sensor_dev_attr_fan1_input.dev_attr.attr, 0) == 0);
    assert(legion_hwmon_sensor_is_visible(&kobj, &sensor_dev_attr_fan2_input.dev_attr.attr, 0) == 0);
    assert(legion_hwmon_sensor_is_visible(&kobj, &sensor_dev_attr_temp3_input.dev_attr.attr, 0) == 0);
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_powermode.attr, 0) == 0);
    struct wmi_fantable_row row = {
        .fan_table_len = FANTABLE_MAX_LEVELS,
        .fan_speed = {0, 1300, 1700, 2100, 2500, 3100, 3400, 3800, 4200, 4600},
    };
    struct fantable_ladder ladder;
    const struct wmi_fantable_row valid_row = row;
    assert(fantable_row_to_ladder(&row, &ladder));
    assert(ladder.level_count == FANTABLE_MAX_LEVELS);
    assert(ladder.rpms[0] == 0 && ladder.rpms[1] == 1300 && ladder.rpms[9] == 4600);
    row.fan_speed[2] = row.fan_speed[1];
    assert(fantable_row_to_ladder(&row, &ladder));
    row.fan_speed[2] = row.fan_speed[1] - 1;
    assert(!fantable_row_to_ladder(&row, &ladder));
    row.fan_table_len = FANTABLE_MAX_LEVELS + 1;
    assert(!fantable_row_to_ladder(&row, &ladder));

    struct fancurve requested = { .fan_speed_unit = FAN_SPEED_UNIT_LEVEL };
    for (size_t p = 0; p < MAXFANCURVESIZE; p++) requested.points[p].speed1 = 2;
    priv.conf = &model_t2cn;
    power_mode = LEGION_WMI_POWERMODE_CUSTOM;
    thermal_mode = LEGION_WMI_POWERMODE_CUSTOM;
    assert(wmi_write_fancurve_custom(&priv, &requested) == 0);
    assert(wmi_calls == 1 && last_payload[0] == LEGION_WMI_POWERMODE_CUSTOM);
    assert(last_payload[6] == 2 && last_payload[0x18] == fancurve_level_min[9]);
    /* Saved SmartFanMode may still say custom while GZ44 is extreme. */
    thermal_mode = LEGION_WMI_POWERMODE_MAX_POWER;
    assert(power_mode == LEGION_WMI_POWERMODE_CUSTOM);
    assert(wmi_write_fancurve_custom(&priv, &requested) == -EOPNOTSUPP);
    assert(wmi_write_fancurve_defaults(&priv, LEGION_WMI_POWERMODE_CUSTOM) == -EOPNOTSUPP);
    assert(wmi_calls == 1);
    power_error = -EIO;
    assert(wmi_write_fancurve_custom(&priv, &requested) == -EIO);
    assert(wmi_calls == 1);
    priv.conf = &model_m3cn_8227;
    assert(wmi_write_fancurve_custom(&priv, &requested) == -EIO);
    power_error = 0;
    /* 83FD & 83JG (R8CN): payload follows live GZ44, writes refused in extreme mode. */
    priv.conf = &model_nscn_83fd;
    power_mode = LEGION_WMI_POWERMODE_CUSTOM;
    thermal_mode = LEGION_WMI_POWERMODE_MAX_POWER;
    assert(wmi_write_fancurve_custom(&priv, &requested) == -EOPNOTSUPP);
    assert(wmi_calls == 1);
    thermal_mode = LEGION_WMI_POWERMODE_PERFORMANCE;
    assert(wmi_write_fancurve_custom(&priv, &requested) == 0);
    assert(wmi_calls == 2 && last_payload[0] == LEGION_WMI_POWERMODE_PERFORMANCE);
    wmi_calls = 1;
    priv.conf = &model_r8cn;
    power_mode = LEGION_WMI_POWERMODE_CUSTOM;
    thermal_mode = LEGION_WMI_POWERMODE_MAX_POWER;
    assert(wmi_write_fancurve_custom(&priv, &requested) == -EOPNOTSUPP);
    assert(wmi_write_fancurve_defaults(&priv, LEGION_WMI_POWERMODE_CUSTOM) == -EOPNOTSUPP);
    assert(fanfullspeed_write_allowed(&priv, true) == -EBUSY);
    assert(fanfullspeed_write_allowed(&priv, false) == 0);
    assert(wmi_calls == 1);
    thermal_mode = LEGION_WMI_POWERMODE_CUSTOM;
    assert(fanfullspeed_write_allowed(&priv, true) == 0);
    assert(wmi_write_fancurve_custom(&priv, &requested) == 0);
    assert(wmi_calls == 2 && last_payload[0] == LEGION_WMI_POWERMODE_CUSTOM);
    wmi_calls = 1;
    priv.conf = &model_m3cn_8227;
    power_mode = LEGION_WMI_POWERMODE_BALANCED;
    assert(wmi_write_fancurve_custom(&priv, &requested) == 0);
    assert(wmi_calls == 2 && last_payload[0] == LEGION_WMI_POWERMODE_BALANCED);
    priv.conf = &model_r3cn;
    power_mode = LEGION_WMI_POWERMODE_CUSTOM;
    thermal_mode = LEGION_WMI_POWERMODE_MAX_POWER;
    assert(fanfullspeed_write_allowed(&priv, true) == -EBUSY);
    assert(fanfullspeed_write_allowed(&priv, false) == 0);
    assert(wmi_write_fancurve_defaults(&priv, LEGION_WMI_POWERMODE_CUSTOM) == -EOPNOTSUPP);
    assert(wmi_calls == 2);
    thermal_mode = (unsigned long)U8_MAX + LEGION_WMI_POWERMODE_CUSTOM + 1;
    assert(fanfullspeed_write_allowed(&priv, true) == -ERANGE);
    thermal_mode = LEGION_WMI_POWERMODE_CUSTOM;
    power_error = -EIO;
    assert(fanfullspeed_write_allowed(&priv, true) == -EIO);
    assert(fanfullspeed_write_allowed(&priv, false) == 0);
    power_error = 0;
    assert(fanfullspeed_write_allowed(&priv, true) == 0);
    assert(wmi_write_fancurve_defaults(&priv, LEGION_WMI_POWERMODE_CUSTOM) == 0);
    assert(wmi_calls == 3 && last_payload[0] == LEGION_WMI_POWERMODE_CUSTOM);
    priv.conf = &model_kwcn;
    power_reads = thermal_reads = 0;
    assert(wmi_fancurve_mode(&priv) == 0 && power_reads == 0 && thermal_reads == 0);

    /* T2CN calibration must use the same live mode as its SFAN payload. */
    firmware_rows[0] = valid_row;
    firmware_rows[0].mode = 0x100;
    firmware_rows[0].fan_id = 1;
    firmware_rows[0].sensor_id = FANTABLE_SENSOR_CPU;
    firmware_rows[1] = firmware_rows[0];
    firmware_rows[1].mode = LEGION_WMI_POWERMODE_BALANCED;
    for (size_t i = 1; i < FANTABLE_MAX_LEVELS; i++) firmware_rows[1].fan_speed[i] += 100;
    firmware_rows[2] = firmware_rows[0];
    firmware_rows[3] = firmware_rows[1];
    for (size_t i = 2; i < 4; i++) {
        firmware_rows[i].fan_id = 2;
        firmware_rows[i].sensor_id = FANTABLE_SENSOR_GPU;
    }
    priv.conf = &model_t2cn;
    power_mode = LEGION_WMI_POWERMODE_CUSTOM;
    thermal_mode = LEGION_WMI_POWERMODE_BALANCED;
    assert(fantable_ensure(&priv) == 0);
    assert(priv.fantable_powermode == LEGION_WMI_POWERMODE_BALANCED);
    assert(priv.fantable_fan1.rpms[1] == valid_row.fan_speed[1] + 100);
    thermal_mode = LEGION_WMI_POWERMODE_CUSTOM;
    failed_row = 0;
    assert(fantable_ensure(&priv) == 0);
    assert(!priv.fantable_fan1_valid && priv.fantable_fan2_valid);
    failed_row = -1;
    assert(fantable_ensure(&priv) == 0); /* Retry a partial refresh, even in the same mode. */
    assert(priv.fantable_fan1_valid && priv.fantable_fan2_valid);
    assert(priv.fantable_fan1.rpms[1] == valid_row.fan_speed[1]);
    thermal_mode = LEGION_WMI_POWERMODE_LOW_POWER;
    assert(fantable_ensure(&priv) == -ENODATA); /* Never use another mode's ladder. */
    thermal_mode = LEGION_WMI_POWERMODE_MAX_POWER;
    assert(fantable_ensure(&priv) == -EOPNOTSUPP);
    priv.conf = &model_m3cn_8227;
    priv.fantable_fan1_valid = priv.fantable_fan2_valid = true;
    priv.current_powermode = priv.fantable_powermode = LEGION_WMI_POWERMODE_CUSTOM;
    power_error = -EIO;
    assert(fantable_ensure(&priv) == -EIO); /* Do not trust a cache after a failed mode read. */
    power_error = 0;

    /* Fan 1 takes the (fan 1, CPU sensor) row whenever one exists; the
     * (fan 1, sensor 0x01) row only fills in when it does not (Q7CN, where
     * sensor 0x04 belongs to fan 4), so models with a CPU row are unchanged
     * whatever the row order. */
    struct wmi_fantable_row cpu_row = valid_row, ic_row = valid_row, gpu_row = valid_row;
    cpu_row.mode = ic_row.mode = gpu_row.mode = LEGION_WMI_POWERMODE_BALANCED;
    cpu_row.fan_id = 1; cpu_row.sensor_id = FANTABLE_SENSOR_CPU;
    ic_row.fan_id = 1; ic_row.sensor_id = FANTABLE_SENSOR_IC;
    for (size_t i = 0; i < FANTABLE_MAX_LEVELS; i++) ic_row.fan_speed[i] += 200;
    gpu_row.fan_id = 2; gpu_row.sensor_id = FANTABLE_SENSOR_GPU;
    const struct wmi_fantable_row *orders[][4] = {
        { &ic_row, &cpu_row, &gpu_row, &gpu_row },  /* IC row first: CPU row still wins */
        { &cpu_row, &ic_row, &gpu_row, &gpu_row },  /* CPU row first */
    };
    for (size_t o = 0; o < 2; o++) {
        for (size_t i = 0; i < 4; i++) firmware_rows[i] = *orders[o][i];
        fantable_refresh(&priv, LEGION_WMI_POWERMODE_BALANCED);
        assert(priv.fantable_fan1_valid && priv.fantable_fan2_valid);
        assert(priv.fantable_fan1.rpms[1] == valid_row.fan_speed[1]);
    }
    /* Q7CN layout: fan 1 / sensor 0x01, fan 2 / GPU, fan 4 / CPU. */
    firmware_rows[0] = ic_row;
    firmware_rows[1] = gpu_row;
    firmware_rows[2] = cpu_row;
    firmware_rows[2].fan_id = 4;
    firmware_rows[3] = gpu_row;
    fantable_refresh(&priv, LEGION_WMI_POWERMODE_BALANCED);
    assert(priv.fantable_fan1_valid && priv.fantable_fan1.rpms[1] == ic_row.fan_speed[1]);
    /* Neither row for fan 1: still no data, as before. */
    firmware_rows[0] = gpu_row;
    firmware_rows[2].fan_id = 4;
    fantable_refresh(&priv, LEGION_WMI_POWERMODE_BALANCED);
    assert(!priv.fantable_fan1_valid && priv.fantable_fan2_valid);

    /* Fan 2 takes the (fan 2, GPU sensor) row whenever one exists; the
     * (fan 2, sensor 0x01) row only fills in when it does not. UACN (#657)
     * without a discrete GPU publishes fan 1 against sensors 0x01/0x04 and
     * fan 2 against sensor 0x01 alone. Rows of another mode never count. */
    struct wmi_fantable_row fan2_ic_row = valid_row, other_mode_row;
    fan2_ic_row.mode = LEGION_WMI_POWERMODE_BALANCED;
    fan2_ic_row.fan_id = 2; fan2_ic_row.sensor_id = FANTABLE_SENSOR_IC;
    for (size_t i = 0; i < FANTABLE_MAX_LEVELS; i++) fan2_ic_row.fan_speed[i] += 300;
    other_mode_row = fan2_ic_row;
    other_mode_row.mode = LEGION_WMI_POWERMODE_LOW_POWER;
    for (size_t i = 0; i < FANTABLE_MAX_LEVELS; i++) other_mode_row.fan_speed[i] += 50;
    firmware_rows[0] = other_mode_row;
    firmware_rows[1] = ic_row;
    firmware_rows[2] = fan2_ic_row;
    firmware_rows[3] = cpu_row;
    fantable_refresh(&priv, LEGION_WMI_POWERMODE_BALANCED);
    assert(priv.fantable_fan1_valid && priv.fantable_fan1.rpms[1] == valid_row.fan_speed[1]);
    assert(priv.fantable_fan2_valid && priv.fantable_fan2.rpms[1] == fan2_ic_row.fan_speed[1]);
    const struct wmi_fantable_row *fan2_orders[][4] = {
        { &fan2_ic_row, &gpu_row, &cpu_row, &ic_row },  /* IC row first: GPU row still wins */
        { &gpu_row, &fan2_ic_row, &cpu_row, &ic_row },  /* GPU row first */
    };
    for (size_t o = 0; o < 2; o++) {
        for (size_t i = 0; i < 4; i++) firmware_rows[i] = *fan2_orders[o][i];
        fantable_refresh(&priv, LEGION_WMI_POWERMODE_BALANCED);
        assert(priv.fantable_fan2_valid && priv.fantable_fan2.rpms[1] == valid_row.fan_speed[1]);
    }
    /* Neither row for fan 2: still no data. */
    firmware_rows[0] = cpu_row;
    firmware_rows[1] = ic_row;
    fantable_refresh(&priv, LEGION_WMI_POWERMODE_BALANCED);
    assert(priv.fantable_fan1_valid && !priv.fantable_fan2_valid);

    /* JYCN (Legion Y9000X IAH7 / Slim 7 16IAH7 82TF, EC 0x8227, #86/#141/#659):
     * ECF2 @0xFE0B0400 maps TSR2/TSR3 @0xC418/0xC419 and fan RPM @0xC406/0xC408,
     * WQA4 publishes mode-agnostic FACT rows (1700..4500 RPM), broken OC/default
     * WMI nodes stay hidden while PL1/PL2/PPAB/cTGP remain visible, and custom
     * fan levels read/write F9F0..F9F9 + F9FA + CUFT under ECMT. */
    {
        struct fancurve jycn_curve;
        struct wmi_fantable_row wqa4_row = {
            .mode = 0, .fan_id = 0, .fan_table_len = FANTABLE_MAX_LEVELS,
            .fan_speed = {1700, 2000, 2200, 2500, 2900, 3300, 3500, 4100, 4300, 4500},
            .sensor_id = 3, .current_fan_max_speed = 4500,
        };
        int calls = wmi_calls;

        priv.conf = &model_jycn;
        priv.fancurve_valid = false;
        assert(priv.conf->access_method_fancurve == ACCESS_METHOD_WMI3);
        assert(priv.conf->access_method_fanfullspeed == ACCESS_METHOD_NO_ACCESS);
        assert(priv.conf->access_method_temperature == ACCESS_METHOD_EC);
        assert(priv.conf->access_method_fanspeed == ACCESS_METHOD_EC);
        assert(priv.conf->ramio_physical_start == 0xFE0B0400);
        assert(!minifancurve_supported(priv.conf) && !lockfancontroller_supported(priv.conf));
        assert(priv.conf->skip_ylogo_light && priv.conf->skip_unusable_oc_attrs);
        fancurve_speed_unit_show(&dev, NULL, unit);
        assert(strcmp(unit, "level\n") == 0);
        assert(fancurve_write_allowed(priv.conf) == -EPERM);
        assert(legion_hwmon_sensor_is_visible(&kobj, &sensor_dev_attr_temp2_input.dev_attr.attr, 0));
        assert(legion_hwmon_sensor_is_visible(&kobj, &sensor_dev_attr_temp3_input.dev_attr.attr, 0) == 0);
        assert(legion_hwmon_sensor_is_visible(&kobj, &sensor_dev_attr_fan1_input.dev_attr.attr, 0));
        assert(legion_hwmon_sensor_is_visible(&kobj, &sensor_dev_attr_fan2_input.dev_attr.attr, 0));
        assert(legion_sysfs_is_visible(&kobj, &dev_attr_fan1_level_rpm_table.attr, 0));
        assert(legion_sysfs_is_visible(&kobj, &dev_attr_fan2_level_rpm_table.attr, 0));
        assert(legion_sysfs_is_visible(&kobj, &dev_attr_fan_fullspeed.attr, 0) == 0);
        assert(legion_sysfs_is_visible(&kobj, &dev_attr_fan_maxspeed.attr, 0) == 0);
        assert(legion_sysfs_is_visible(&kobj, &dev_attr_lockfancontroller.attr, 0) == 0);
        assert(legion_sysfs_is_visible(&kobj, &dev_attr_cpu_shortterm_powerlimit.attr, 0));
        assert(legion_sysfs_is_visible(&kobj, &dev_attr_cpu_longterm_powerlimit.attr, 0));
        assert(legion_sysfs_is_visible(&kobj, &dev_attr_gpu_ppab_powerlimit.attr, 0));
        assert(legion_sysfs_is_visible(&kobj, &dev_attr_gpu_ctgp_powerlimit.attr, 0));
        assert(legion_sysfs_is_visible(&kobj, &dev_attr_cpu_oc.attr, 0) == 0);
        assert(legion_sysfs_is_visible(&kobj, &dev_attr_gpu_oc.attr, 0) == 0);
        assert(legion_sysfs_is_visible(&kobj, &dev_attr_cpu_peak_powerlimit.attr, 0) == 0);
        assert(legion_sysfs_is_visible(&kobj, &dev_attr_cpu_default_powerlimit.attr, 0) == 0);
        assert(legion_sysfs_is_visible(&kobj, &dev_attr_cpu_apu_sppt_powerlimit.attr, 0) == 0);
        assert(legion_sysfs_is_visible(&kobj, &dev_attr_cpu_cross_loading_powerlimit.attr, 0) == 0);
        assert(legion_sysfs_is_visible(&kobj, &dev_attr_gpu_default_ppab_ctrgp_powerlimit.attr, 0) == 0);
        assert(legion_sysfs_is_visible(&kobj, &dev_attr_gpu_temperature_limit.attr, 0) == 0);
        assert(legion_sysfs_is_visible(&kobj, &dev_attr_gpu_boost_clock.attr, 0) == 0);

        for (size_t i = 0; i < 4; i++) firmware_rows[i] = wqa4_row;
        fantable_refresh(&priv, LEGION_WMI_POWERMODE_CUSTOM);
        assert(priv.fantable_fan1_valid && priv.fantable_fan2_valid);
        assert(priv.fantable_fan1.rpms[0] == 1700 && priv.fantable_fan2.rpms[9] == 4500);

        memset(ec_space, 0, sizeof(ec_space));
        ec_space[JYCN_FLAG_ADDR] = 0x20; /* LERR bit preserved across CUFT set */
        jycn_locks = jycn_unlocks = 0;
        assert(read_fancurve(&priv, &jycn_curve) == 0);
        assert(jycn_curve.points[0].speed1 == 1 && jycn_curve.points[9].speed1 == 10);
        assert(jycn_locks == 1 && jycn_unlocks == 1);

        jycn_curve.points[1].speed1 = 1;
        jycn_curve.points[5].speed1 = 50; /* clamped into 1..10 */
        power_mode = LEGION_WMI_POWERMODE_CUSTOM;
        assert(wmi_write_fancurve_defaults(&priv, LEGION_WMI_POWERMODE_CUSTOM) == -EPERM);
        allow_unvalidated_fancurve = true;
        ec_readonly = true;
        assert(wmi_write_fancurve_custom(&priv, &jycn_curve) == -EPERM);
        ec_readonly = false;
        jycn_lock_err = -EBUSY;
        assert(wmi_write_fancurve_custom(&priv, &jycn_curve) == -EBUSY);
        jycn_lock_err = 0;
        power_mode = LEGION_WMI_POWERMODE_MAX_POWER;
        assert(wmi_write_fancurve_custom(&priv, &jycn_curve) == -EOPNOTSUPP);
        power_mode = LEGION_WMI_POWERMODE_CUSTOM;
        assert(wmi_write_fancurve_custom(&priv, &jycn_curve) == 0);
        assert(wmi_calls == calls);
        assert(ec_space[JYCN_F9F0_ADDR + 1] == 1 && ec_space[JYCN_F9F0_ADDR + 5] == MAX_FAN_LEVEL);
        assert(ec_space[JYCN_F9FA_ADDR] == LEGION_WMI_POWERMODE_BALANCED);
        assert(ec_space[JYCN_FLAG_ADDR] == (0x20 | JYCN_CUFT_BIT));
        assert(read_fancurve(&priv, &jycn_curve) == 0);
        assert(jycn_curve.points[1].speed1 == 1 && jycn_curve.points[5].speed1 == MAX_FAN_LEVEL);
        assert(wmi_write_fancurve_defaults(&priv, LEGION_WMI_POWERMODE_CUSTOM) == 0);
        assert(ec_space[JYCN_F9F0_ADDR + 5] == 6);
        allow_unvalidated_fancurve = false;
        memset(ec_space, 0, sizeof(ec_space));
        io_count = 0;
    }

    /* A resize must publish the new size, or the store is a silent no-op: the
     * sentinel/replication blocks reshape points[] against the *old* size, and
     * ec_write_fancurve_legion() then zero-fills and writes EXT_FAN_POINTS_SIZE
     * from that same stale field. */
    struct fancurve resized;
    memset(&resized, 0, sizeof(resized));
    for (size_t p = 0; p < MAXFANCURVESIZE; p++) {
        resized.points[p].speed1 = (u8)(p + 1);
        resized.points[p].cpu_max_temp_celsius = 40;
        resized.points[p].ic_max_temp_celsius = 40;
        resized.points[p].gpu_max_temp_celsius = 40;
    }
    resized.size = MAXFANCURVESIZE;
    assert(!fancurve_set_size(&resized, 0, true));
    assert(!fancurve_set_size(&resized, MAXFANCURVESIZE + 1, true));
    assert(resized.size == MAXFANCURVESIZE); /* A rejected resize must not shrink. */
    /* Shrink: the new last point keeps 127 so the EC can always reach full speed. */
    assert(fancurve_set_size(&resized, MAXFANCURVESIZE - 4, true));
    assert(resized.size == MAXFANCURVESIZE - 4);
    assert(resized.points[MAXFANCURVESIZE - 5].cpu_max_temp_celsius == 127);
    assert(resized.points[MAXFANCURVESIZE - 5].ic_max_temp_celsius == 127);
    assert(resized.points[MAXFANCURVESIZE - 5].gpu_max_temp_celsius == 127);
    assert(resized.points[MAXFANCURVESIZE - 4].speed1 == MAXFANCURVESIZE - 3);
    /* Grow: new entries must replicate the previous last point, not keep stale ones. */
    assert(fancurve_set_size(&resized, MAXFANCURVESIZE, true));
    assert(resized.size == MAXFANCURVESIZE);
    for (size_t p = MAXFANCURVESIZE - 4; p < MAXFANCURVESIZE; p++) {
        assert(resized.points[p].speed1 == resized.points[MAXFANCURVESIZE - 5].speed1);
        assert(resized.points[p].cpu_max_temp_celsius == 127);
    }

    /* A stale model flag must never cause reads/writes to a placeholder offset. */
    const struct ec_register_offsets *unmapped[] = {
        &ec_register_offsets_ideapad_v0, &ec_register_offsets_ideapad_v1,
        &ec_register_offsets_loq_v0, &ec_register_offsets_loq_v1
    };
    struct ecram ram = {0};
    bool state;
    conf = model_v0;
    priv.conf = &conf;
    for (size_t i = 0; i < sizeof(unmapped) / sizeof(unmapped[0]); i++) {
        conf.registers = unmapped[i];
        assert(!minifancurve_supported(&conf));
        assert(!lockfancontroller_supported(&conf));
        assert(ec_read_minifancurve(&ram, &conf, &state) == -EOPNOTSUPP);
        assert(ec_write_minifancurve(&ram, &conf, true) == -EOPNOTSUPP);
        assert(ec_read_lockfancontroller(&ram, &conf, &state) == -EOPNOTSUPP);
        assert(ec_write_lockfancontroller(&ram, &conf, true) == -EOPNOTSUPP);
        assert(io_count == 0);
        assert(!legion_hwmon_fancurve_is_visible(&kobj, &sensor_dev_attr_minifancurve.dev_attr.attr, 0));
        assert(!legion_sysfs_is_visible(&kobj, &dev_attr_lockfancontroller.attr, 0));
    }
    conf = model_v0;
    assert(minifancurve_supported(&conf) && lockfancontroller_supported(&conf));
    assert(ec_write_minifancurve(&ram, &conf, true) == 0);
    assert(ec_write_lockfancontroller(&ram, &conf, true) == 0);
    assert(io_count == 2);
    /* K9CN (Legion 7 16ARHA7 82UH, EC 0x5507, #678): on K9CN46WW the v0 EC
     * curve bytes did not keep a written point and both fans stayed at
     * 0 RPM until the EC was power-cycled, so the EC fan curve and the
     * minifancurve byte are only written with allow_unvalidated_fancurve.
     * The ERAX window is the one its DSDT declares. */
    assert(model_k9cn.access_method_fancurve == ACCESS_METHOD_EC);
    assert(model_k9cn.embedded_controller_id == 0x5507);
    assert(model_k9cn.ramio_physical_start == 0xFE0B0400);
    assert(minifancurve_supported(&model_k9cn));
    assert(fancurve_write_allowed(&model_k9cn) == -EPERM);
    assert(ec_write_minifancurve(&ram, &model_k9cn, false) == -EPERM);
    assert(io_count == 2);
    allow_unvalidated_fancurve = true;
    assert(fancurve_write_allowed(&model_k9cn) == 0);
    assert(ec_write_minifancurve(&ram, &model_k9cn, false) == 0);
    assert(io_count == 3);
    allow_unvalidated_fancurve = false;
    /* The three power-limit attributes are WMI3-only: without
     * access_method_powerlimits they must not appear in sysfs at all,
     * instead of existing as permanently -EINVAL files (GKCN65WW). */
    assert(!legion_sysfs_is_visible(&kobj, &dev_attr_cpu_temperature_limit.attr, 0));
    assert(!legion_sysfs_is_visible(&kobj, &dev_attr_cpu_l1_tau.attr, 0));
    assert(!legion_sysfs_is_visible(&kobj, &dev_attr_gpu_power_target_offset.attr, 0));
    conf.access_method_powerlimits = ACCESS_METHOD_WMI3;
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_cpu_temperature_limit.attr, 0));
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_cpu_l1_tau.attr, 0));
    assert(legion_sysfs_is_visible(&kobj, &dev_attr_gpu_power_target_offset.attr, 0));
    /* 82XT (LYCN, #677): wmi_read_powermode must query GetThermalMode (0x37)
     * instead of GetSmartFanMode (0x2D, which triggers SSFM(1, 0) dGPU 0xC0
     * notifies and a 100 ms sleep), while preserving level unit and SFAN
     * active-mode payload behavior from model_m3cn_8227. */
    {
        struct fancurve lycn_req = { .fan_speed_unit = FAN_SPEED_UNIT_LEVEL };
        int pm = -1;
        for (size_t p = 0; p < MAXFANCURVESIZE; p++)
            lycn_req.points[p].speed1 = 2;
        smartfan_reads = thermal_reads = 0;
        power_mode = LEGION_WMI_POWERMODE_PERFORMANCE;
        thermal_mode = LEGION_WMI_POWERMODE_BALANCED;
        power_error = 0;
        assert(wmi_read_powermode(&model_m3cn_8227, &pm) == 0);
        assert(pm == LEGION_WMI_POWERMODE_PERFORMANCE);
        assert(smartfan_reads == 1 && thermal_reads == 0);
        assert(wmi_read_powermode(&model_lycn_82xt, &pm) == 0);
        assert(pm == LEGION_WMI_POWERMODE_BALANCED);
        assert(smartfan_reads == 1 && thermal_reads == 1);
        power_error = -EIO;
        pm = LEGION_WMI_POWERMODE_LOW_POWER;
        assert(wmi_read_powermode(&model_lycn_82xt, &pm) == -EIO);
        assert(pm == LEGION_WMI_POWERMODE_LOW_POWER);
        power_error = 0;
        have_guid = true;
        priv.conf = &model_lycn_82xt;
        fancurve_speed_unit_show(&dev, NULL, unit);
        assert(strcmp(unit, "level\n") == 0);
        assert(legion_sysfs_is_visible(&kobj, &dev_attr_fan1_level_rpm_table.attr, 0));
        int calls_before = wmi_calls;
        power_mode = LEGION_WMI_POWERMODE_CUSTOM;
        assert(wmi_write_fancurve_custom(&priv, &lycn_req) == 0);
        assert(wmi_calls == calls_before + 1 && last_payload[0] == LEGION_WMI_POWERMODE_CUSTOM);
    }
    /* M1CN (82Y4, M1CN48WW): the write gate opens only on the validated
     * machine, and every write needs AC and live custom mode, also when an
     * untested BIOS is opted in with allow_unvalidated_fancurve. */
    {
        struct legion_private m1cn = { .conf = &model_m1cn };
        struct device m1cn_dev = { &m1cn };
        struct kobject m1cn_kobj = { &m1cn_dev };
        int calls = wmi_calls;

        /* The OC toggles are firmware stubs, the power limits are not. */
        assert(!legion_sysfs_is_visible(&m1cn_kobj, &dev_attr_cpu_oc.attr, 0));
        assert(!legion_sysfs_is_visible(&m1cn_kobj, &dev_attr_gpu_oc.attr, 0));
        assert(legion_sysfs_is_visible(&m1cn_kobj, &dev_attr_cpu_longterm_powerlimit.attr, 0));

        assert(fancurve_write_allowed(&model_m1cn) == -EPERM);
        dmi_fields[DMI_PRODUCT_NAME] = "82Y4";
        dmi_fields[DMI_BIOS_VERSION] = "M1CN48WW";
        assert(fancurve_write_allowed(&model_m1cn) == 0);
        dmi_fields[DMI_BIOS_VERSION] = "M1CN31WW";
        assert(fancurve_write_allowed(&model_m1cn) == -EPERM);

        power_mode = LEGION_WMI_POWERMODE_CUSTOM; /* saved request, not live */
        thermal_mode = LEGION_WMI_POWERMODE_BALANCED;
        assert(wmi_write_fancurve_custom(&m1cn, &requested) == -EOPNOTSUPP);
        thermal_mode = LEGION_WMI_POWERMODE_CUSTOM;
        ac_supply = 0;
        assert(wmi_write_fancurve_custom(&m1cn, &requested) == -ENOLINK);
        ac_supply = -ENODEV;
        assert(wmi_write_fancurve_custom(&m1cn, &requested) == -ENOLINK);
        assert(wmi_calls == calls);
        ac_supply = 1;
        assert(wmi_write_fancurve_custom(&m1cn, &requested) == 0);
        assert(wmi_calls == calls + 1 && last_payload[0] == 0xff);
    }
    printf("PASS: %zu point-attribute cases, unit gates and guarded EC controls\n", cases);
    return 0;
}
"""
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "fancurve.c")
            binary = Path(directory, "fancurve")
            path.write_text("\n".join(code))
            subprocess.run(
                [
                    os.environ.get("CC", "gcc"),
                    "-std=gnu11",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-Wno-unused-parameter",
                    "-Wno-unused-const-variable",
                    # kbuild does not enable -Wsign-compare, so extracting these
                    # functions into userspace gcc surfaces int/size_t comparisons
                    # that are safe because the operands are validated first.
                    "-Wno-sign-compare",
                    # kbuild accepts the aligned packed members used to fill the
                    # fan-table payload; userspace gcc warns about the addresses.
                    "-Wno-address-of-packed-member",
                    str(path),
                    "-o",
                    str(binary),
                ],
                check=True,
            )
            subprocess.run([str(binary)], check=True)
