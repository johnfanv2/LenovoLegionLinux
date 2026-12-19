# Mainline Linux Kernel Migration & Upstreaming Guide

This document defines the three-layer architecture that allows LenovoLegionLinux (LLL) to coexist cleanly with the mainline Linux `drivers/platform/x86/lenovo/` WMI drivers today and progressively transition modern Lenovo Legion laptops to a pure-userspace stack as the remaining WMI features land upstream.

---

## Architecture Overview

| Layer | Scope | Status |
|---|---|---|
| **Layer 1: Non-intrusive kernel coexistence** | `kernel_module/legion-laptop.c` | Implemented |
| **Layer 2: Dual-backend userspace** | `python/legion_linux/` (`legion.py`, `legion_gui.py`) & `extra/service/legiond/` | Implemented |
| **Layer 3: Upstream WMI work** | Linux `drivers/platform/x86/lenovo/` (`platform-driver-x86@vger.kernel.org`) | In progress upstream by others; LLL reviews and tests (status below) |

### Layer 1: Kernel Module Coexistence

On kernels with mainline Lenovo WMI drivers (`CONFIG_LENOVO_WMI_GAMEZONE` / `CONFIG_LENOVO_WMI_EVENTS`, Linux 6.17+), `legion_laptop` operates as a supplemental gap-filler instead of racing with in-tree drivers:

1. **Deterministic load order:** `MODULE_SOFTDEP("pre: ideapad_laptop lenovo_wmi_gamezone lenovo_wmi_other lenovo_wmi_events lenovo_wmi_capdata")` ensures mainline drivers bind shared WMI devices first. On older kernels without those modules, `modprobe` ignores the missing names harmlessly.
2. **WMI non-interference:**
   - The GameZone method block (`887B54E3-DDDC-4B2C-8B88-68A26A8835D0`) has no notify ID and methods are called directly by GUID, so `legion_wmi_probe()` declines binding it whenever `CONFIG_LENOVO_WMI_GAMEZONE` is enabled (or `model_config.leave_gamezone_wmi_unbound` is set).
   - The fan/thermal event block (`D320289E-8FEA-41E0-86F9-611D83151B5F`) is left to `lenovo-wmi-events` when `CONFIG_LENOVO_WMI_EVENTS` is enabled.
   - Override escape hatch: `bind_gamezone_wmi=1`.
3. **Automatic `platform-profile` yield:**
   - When `CONFIG_LENOVO_WMI_GAMEZONE` is enabled and the laptop uses WMI GameZone power modes, `legion_laptop` skips registering a duplicate `platform-profile` provider so global `/sys/firmware/acpi/platform_profile_choices` does not lose modes via provider intersection.
   - EC-only models and kernels `< 6.17` continue registering `legion_laptop`'s provider unchanged.
   - Override escape hatches: `enable_platformprofile=0` (always off) or `force_platformprofile=1` (always register).

### Layer 2: Dual-Backend Userspace

Both the Python toolkit (`legion_cli`, `legion_gui`) and `legiond` prefer standard mainline interfaces and fall back to `legion_laptop` automatically:

- **Power profile (`PlatformProfileFeature` & `legiond`):** Scans `/sys/class/platform-profile/platform-profile-*/name` and selects `lenovo-wmi-gamezone` first, then `lenovo-legion`, then any other class provider, then `/sys/firmware/acpi/platform_profile`. Both `legion_gui` and `legiond` watch the resolved provider file rather than hardcoding the legacy ACPI path (which rejects `custom` by design).
- **Power & thermal limits (`FirmwareAttributeIntFeature`):** Prefers readable `/sys/class/firmware-attributes/lenovo-wmi-other*/attributes/<attr>/current_value` (with dynamic `min_value` / `max_value` / `scalar_increment`) and falls back to `legion_laptop` sysfs attributes if absent or returning `-EINVAL`:
  - `ppt_pl1_spl` → `cpu_longterm_powerlimit`
  - `ppt_pl2_sppt` → `cpu_shortterm_powerlimit`
  - `ppt_pl3_fppt` → `cpu_peak_powerlimit`
  - `ppt_pl1_apu_spl` → `cpu_apu_sppt_powerlimit`
  - `ppt_cpu_cl` → `cpu_cross_loading_powerlimit`
  - `dgpu_boost_clk` → `gpu_boost_clock`
  - `gpu_nv_ctgp` → `gpu_ctgp_powerlimit`
  - `gpu_nv_ppab` → `gpu_ppab_powerlimit`
  - `gpu_temp` → `gpu_temperature_limit`
- **Battery conservation & Fn lock:** Prefer `ideapad_acpi` (`VPC2004:00`), falling back to `legion_laptop`.

---

## Layer 3: Upstream Status and Firmware Reference (`drivers/platform/x86/lenovo/`)

The monolithic `legion-laptop.c` (~12.9k lines, including raw EC RAM `ioremap`/`inb`/`outb` for 2020–2022 models) is not suitable for mainline submission as-is. In `pdx86` `for-next`, `lenovo-wmi-gamezone` already enables `max-power` and `custom` natively on Legion laptops with `profile_support_ver >= 6` (using a denylist `fwbug_list` for broken handhelds). Two WMI features still keep users of modern Legion laptops on the out-of-tree module: the fan full-speed switch and the fan curve table.

### Status (as of 2026-12-19)

LLL raised both features in an RFC on `platform-driver-x86` ([thread](https://lore.kernel.org/all/179757393008.187073.10858116710642468145@outlook.com/T/)). Both were already being worked on upstream, so **LLL does not submit its own patch series**. LLL reviews and tests the upstream series and contributes the per-firmware notes kept above each `model_config` in `kernel_module/legion-laptop.c`.

| Feature | Upstream work | State |
|---|---|---|
| hwmon PWM channels (`pwmX`, `pwmX_enable`) | Rong Zhang, "lenovo-wmi-other: Improve fan reporting and add simulated PWM control" | v2 under review; the base for the two rows below |
| Fan full speed | Vladyslav Karpenko, "lenovo-wmi-other: Expose fan full speed via pwm1_enable" | To be carried in the fan curve series |
| Fan curve | Punnay Sharma, `lenovo-wmi-fan` series (read-only first, write support later) | Planned for after v7.5-rc1 |

Direction set by maintainer feedback in that thread:

- Refer to WMI interfaces by MOF class name (`LENOVO_FAN_METHOD`, `LENOVO_FAN_TABLE_DATA`), not by ACPI object name (`WMAB`, `WMAE`). Object names are not guaranteed to be the same on every firmware.
- `LENOVO_FAN_TABLE_DATA` becomes a new component type in `wmi-capdata.c`, next to `LENOVO_FAN_TEST_DATA`.
- The Fan Method driver is registered as a component of `lenovo-wmi-other`, not as a standalone driver, so the curve points and `pwm1`/`pwm1_enable` sit on one hwmon device.
- Level indices are the standard unit of the fan table; any other unit is a quirk. If `LENOVO_FAN_TABLE_DATA` is missing or invalid, the unit is unknown and the auto point channels stay hidden unless a quirk entry or a module parameter selects a unit.
- The level table is shared by all fans, so only `pwm1_auto_point*` is exposed and it controls all fans.
- `pwm1_auto_pointX_pwm` maps the target RPM of each level to 0–255 (proposed: the mean over all fans), **not** the level index. A valid level can map to 0 RPM, so an index mapping would be wrong.
- Full speed is `pwm1_enable`: `0` = full speed, `2` = automatic control.

Still open upstream:

- Whether enabling full speed is refused outside Custom mode, or accepted everywhere with the limitation documented.
- Whether the per-point minimum levels (see below) are enforced on write.

Consequence for LLL: once these interfaces land, the Layer 2 userspace needs a mainline backend for full speed and the fan curve, with different semantics from `legion_laptop` (pwm values represent RPM, not `round(pwm * 10 / 255)` levels, and there is no `pwm2` curve). This is not implemented yet and should wait until the upstream ABI is final. The sysfs behaviour of `legion_laptop` itself does not change.

### Firmware reference: fan full speed

- **WMI method block GUID:** `DC2A8805-3A8C-41BA-A6F7-092E0089CD3B` (Other Method, already bound by `lenovo-wmi-other`)
- **Feature ID:** `LWMI_DEVICE_ID_FAN` (`0x04`), feature `0x02` (`0x04020000`), read and written with `GetFeatureValue` (`17`) / `SetFeatureValue` (`18`); it toggles the EC `FNST`/`FFON` bit. Availability is advertised in `LENOVO_CAPABILITY_DATA_00`.
- **Custom mode limitation:** outside Custom mode (`0xFF`) the firmware accepts and stores the bit, but the fans do not change. `legion_laptop` rejects enabling outside Custom mode and always allows disabling.
- **How common it is:** 35 `model_config` entries in `legion-laptop.c` use this switch and 24 of them are flagged as custom-only. The other 11 are not known to work outside Custom mode; they are just untested. The limitation was seen on hardware on a few firmwares (e.g. NRCN20WW, Q7CN, QNCN) and the flag was then applied to firmwares with matching AML.

### Firmware reference: `LENOVO_FAN_TABLE_DATA`

- **WMI data block GUID:** `87FB2A6D-D802-48E7-9208-4576C5F5C8D8`
- **Purpose:** per-(mode, fan, sensor) rows with a 10-level RPM ladder and min/max RPM bounds. The ladder is what a level index refers to.
- **Packed WMI row layout** (checked against Legion Zone v3 firmwares — KWCN, Q7CN, Q6CN, QNCN, S2CN, N0CN, LZCN):
  ```c
  #define LWMI_FANTABLE_MAX_LEVELS 10

  struct lwmi_fantable_row {
  	__le16 mode;
  	__le16 fan_id;
  	__le32 fan_table_len;
  	__le16 fan_speed[LWMI_FANTABLE_MAX_LEVELS];
  	__le32 sensor_id;
  	__le32 sensor_table_len;
  	__le16 sensor_temp[LWMI_FANTABLE_MAX_LEVELS];
  	u8 start_only_upward_adjust_nbr;
  	u8 end_only_upward_adjust_nbr;
  	__le16 current_fan_max_speed;
  	u8 design_max_fan_speed_nbr;
  	u8 reserved;
  	__le16 current_fan_min_speed;
  	__le16 fan_speed_step;
  	__le16 max_sensor_temp;
  	__le16 min_sensor_temp;
  	__le16 sensor_temp_step;
  } __packed;
  ```
- **Mode mapping & invariants:**
  - Standard modes match GameZone thermal mode IDs (`1` = quiet, `2` = balanced, `3` = performance).
  - Legion Zone firmware encodes Custom mode rows as `0x100` (GameZone mode `0xFF`) and Extreme mode rows as `0xE1` (GameZone mode `0xE0`).
  - Sensor IDs: `0x01` = IC/chassis, `0x04` = CPU, `0x05` = GPU. (On some SKUs such as 83F5/Q7CN, fan 1 uses sensor `0x01` rather than `0x04`.)
  - Reject rows with `fan_table_len > 10`, non-monotonic RPM arrays, or zero max RPM.
  - Keep leading zero-RPM entries (idle fan-stop) so level index `i + 1` always maps to `fan_speed[i]`. On T2CN33WW, for example, level 1 is 0 RPM.
- **Ladders are per fan:** on two-fan models they are close (KWCN54WW: 4400/4600 RPM at level 9, 5400/5400 at level 10). On three-fan models they can differ a lot (SMCN19WW: 1700..5200 RPM on fan 1, 1700..5400 on fan 2, 1500..6500 on the small third fan).

### Firmware reference: `LENOVO_FAN_METHOD`

- **WMI method block GUID:** `92549549-4bde-4f06-ac04-ce8bf898dbaa`
- **Method IDs:**
  - `5` (`Fan_Get_Table`): input `u8 params[2] = { 0, 0 }` (two zero bytes are required by firmwares such as NXCN and ignored by the others); returns `fan_table_length` + `u32 fan_speed[10]`.
  - `6` (`Fan_Set_Table`): input 64-byte (`0x40`) buffer:
    - Byte `0x00`: `FSTM` (thermal mode ID; `0xFF` for Custom mode)
    - Byte `0x01`: `FSID` (`0`; one table for all fans)
    - Bytes `0x02..0x05`: `FSTL` (table length)
    - Bytes `0x06 + 2 * i` (`i = 0..9`): `FSS0..FSS9` (per-point speed level `1..10`)
- **Differences between firmwares:**
  - The mode byte is checked on some firmwares (R3CN44WW and LZCN32WW accept `1`, `2`, `3`, `0xFF` and `0xE0`, as reported upstream) and ignored on others (Q7CN ignores both the mode and the `FSID` byte).
  - In Extreme mode (`0xE0`), `Fan_Get_Table` on Q7CN returns a static `1..10` placeholder, not the live table.
  - No firmware read so far has per-fan level tables through this interface.
- **Thermal safety facts:**
  1. **Unit:** Legion Zone v3 firmwares take **level indices `1..10`**, not percentages `0..100`. The AML read so far (e.g. Q7CN) copies the bytes to the EC without a range check. An 82WM on LPCN59WW powered off about 6 seconds after one point was set to `50`. Of the 38 `model_config` entries in `legion-laptop.c` that use this interface, 31 are handled as level-indexed. The other seven still send percent (N2CN explicitly, the rest through the driver's old default); none of them is confirmed to take percent, so they are not evidence for a second unit.
  2. **Per-point minimum levels:** `{1, 1, 1, 1, 1, 1, 1, 1, 3, 5}` is what Lenovo Legion Toolkit applies (`GodModeControllerV2.GetMinimumFanTableAsync()`). The firmware does not enforce it, and it is not known whether it comes from Lenovo's own software. An all-ones table has not been tested. `legion_laptop` enforces the floors as a conservative default and replaces unset (zero) points with `1..10` before writing.
  3. **Mode & power:** custom fan tables are applied by the EC only in Custom mode (`0xFF`) on AC.

---

## Testing an Upstream Series on Hardware

The series are posted to `platform-driver-x86@vger.kernel.org` (Maintainers: Mark Pearson `<mpearson-lenovo@squebb.ca>`, Derek J. Clark `<derekjohn.clark@gmail.com>`, Rong Zhang `<i@rong.moe>`; pdx86: Hans de Goede `<hansg@kernel.org>`, Ilpo Järvinen `<ilpo.jarvinen@linux.intel.com>`; CC: `linux-hwmon@vger.kernel.org`). To test one:

1. Apply it on the base it declares (for example with `b4 shazam <message-id>`), normally on top of `git://git.kernel.org/pub/scm/linux/kernel/git/pdx86/platform-drivers-x86.git` (`for-next`).
2. Test on real hardware with `legion_laptop` **unloaded**:
   ```bash
   sudo dmesg | grep -i lenovo
   sensors
   cat /sys/class/platform-profile/platform-profile-*/{name,choices,profile}
   ls /sys/class/firmware-attributes/lenovo-wmi-other-*/attributes/
   ```
3. Full speed: write `0` and then `2` to `pwm1_enable` in each platform profile, on AC and on battery, and note in which profiles the fans actually react.
4. Fan curve (read-only at first): compare the `pwm1_auto_point*` values with the level table and the `fan1_level_rpm_table`/`fan2_level_rpm_table` ladders that `legion_laptop` reports on the same machine.
5. Reply on the list with a `Tested-by:` tag and the exact DMI product name, BIOS version, and EC firmware version.

---

## Legacy Scope (Why `kernel_module/` Remains Optional)

Pre-WMI Legion models (roughly 2020–2022, `ACCESS_METHOD_EC` / `EC2` / `EC3`) lack the `LENOVO_FAN_METHOD` fan-table methods and require direct ITE EC RAM access. Because mainline `platform-drivers-x86` does not accept unsynchronized raw EC memory writes, `kernel_module/` remains available as an optional module for those legacy models and for LTS distributions running kernels older than 6.17.
