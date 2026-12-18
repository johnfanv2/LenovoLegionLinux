# Mainline Linux Kernel Migration & Upstreaming Guide

This document defines the three-layer architecture that allows LenovoLegionLinux (LLL) to coexist cleanly with the mainline Linux `drivers/platform/x86/lenovo/` WMI drivers today and progressively transition modern Lenovo Legion laptops to a pure-userspace stack as the remaining WMI features land upstream.

---

## Architecture Overview

| Layer | Scope | Status |
|---|---|---|
| **Layer 1: Non-intrusive kernel coexistence** | `kernel_module/legion-laptop.c` | Implemented |
| **Layer 2: Dual-backend userspace** | `python/legion_linux/` (`legion.py`, `legion_gui.py`) & `extra/service/legiond/` | Implemented |
| **Layer 3: Upstream WMI patch series** | Linux `drivers/platform/x86/lenovo/` (`platform-drivers-x86@vger.kernel.org`) | Patch specification below |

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
  - `ppt_apu_sppt` → `cpu_apu_sppt_powerlimit`
  - `ppt_cpu_cl` → `cpu_cross_loading_powerlimit`
  - `gpu_nv_ctgp` → `gpu_ctgp_powerlimit`
  - `gpu_nv_ppab` → `gpu_ppab_powerlimit`
  - `gpu_temp_limit` → `gpu_temperature_limit`
- **Battery conservation & Fn lock:** Prefer `ideapad_acpi` (`VPC2004:00`), falling back to `legion_laptop`.

---

## Layer 3: Upstream Patch Series Plan (`drivers/platform/x86/lenovo/`)

The monolithic `legion-laptop.c` (~12.9k lines, including raw EC RAM `ioremap`/`inb`/`outb` for 2020–2022 models) is not suitable for mainline submission as-is. Instead, the remaining clean WMI features should be submitted against `linux-platform-drivers-x86` (`for-next`) as four small, reviewable patches.

### Patch 1/4: `platform/x86: lenovo-wmi-capdata: Add LENOVO_FAN_TABLE_DATA support`

- **Target:** `drivers/platform/x86/lenovo/wmi-capdata.c` & `wmi-capdata.h`
- **WMI Data Block GUID:** `87FB2A6D-D802-48E7-9208-4576C5F5C8D8` (`LENOVO_FAN_TABLE_DATA`)
- **Purpose:** Parse the per-(mode, fan, sensor) 10-level RPM ladders and min/max RPM bounds so userspace and the fan-table writer know the exact RPM ladder for the active power mode.
- **Packed WMI row layout** (verified against Legion Zone v3 firmwares — KWCN, Q7CN, Q6CN, QNCN, S2CN, N0CN, LZCN):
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
  - Preserve leading zero-RPM entries (idle fan-stop) so level index `i + 1` always maps to `fan_speed[i]`.

### Patch 2/4: `platform/x86: lenovo-wmi-other: Add WMI fan curve control via hwmon`

- **Target:** `drivers/platform/x86/lenovo/wmi-other.c` (or a dedicated `wmi-fan.c` component bound to `WMAB`)
- **WMI Method Block GUID:** `92549549-4bde-4f06-ac04-ce8bf898dbaa` (`LENOVO_FAN_METHOD`, `WMAB`)
- **Method IDs:**
  - `0x06` (`Fan_Get_Table`): input `u8 params[2] = { 0, 0 }` (2 zero bytes required by firmwares such as NXCN); returns `fan_table_length` + `u32 fan_speed[10]`.
  - `0x05` (`Fan_Set_Table`): input 64-byte (`0x40`) buffer:
    - Byte `0x00`: `FSTM` (thermal mode ID; `0xFF` for Custom mode)
    - Byte `0x01`: `FSID` (`0` = shared table for all fans)
    - Bytes `0x02..0x05`: `FSTL` (table length)
    - Bytes `0x06 + 2 * i` (`i = 0..9`): `FSS0..FSS9` (per-point speed level `1..10`)
- **Critical thermal safety constraints (must be enforced in-kernel):**
  1. **Unit safety:** Legion Zone v3 firmwares take **level indices `1..10`**, NOT percentages `0..100`. Sending `100` into a level-indexed firmware has caused immediate thermal power-offs (e.g. LPCN59WW / Q7CN). Gate write support strictly on firmwares with validated `LENOVO_FAN_TABLE_DATA` ladders (or explicit allowlist).
  2. **Per-point minimum floor:** Enforce minimum levels `{1, 1, 1, 1, 1, 1, 1, 1, 3, 5}` (returning `-EOPNOTSUPP` below floor) and seed an all-zero table with `{1..10}` before writing.
  3. **Mode & power gating:** Custom fan tables are applied by the EC only in Custom mode (`0xFF`) on AC; reject or warn when attempting writes in Extreme mode (`0xE0`), where `Fan_Get_Table` returns a static `1..10` placeholder.
- **Proposed `hwmon` ABI:**
  - `pwm1_auto_point[1-10]_pwm` (0–255 mapped via `DIV_ROUND_CLOSEST(pwm * 10, 255)` to level `1..10`).
  - Document in `Documentation/ABI/testing/sysfs-class-hwmon-lenovo-wmi`.

### Patch 3/4: `platform/x86: lenovo-wmi-other: Add fan full-speed toggle via hwmon`

- **Target:** `drivers/platform/x86/lenovo/wmi-other.c`
- **WMI Method Block GUID:** `DC2A8805-3A8C-41BA-A6F7-092E0089CD3B` (`WMAE`, already bound by `lenovo-wmi-other`)
- **Feature ID:** `0x04020000` (`OtherMethodFeature_FAN_FULLSPEED` — reads/writes EC `FNST`/`FFON` bit via WMAE get/set methods `0x11` / `0x12`)
- **Proposed `hwmon` ABI:**
  - `pwm1_enable`: `0` = full-speed enabled, `2` = automatic EC fan control.
  - Gate enabling (`0`) on Custom mode (`0xFF`) for firmwares where Balanced/Performance ignores the bit; always permit disabling (`2`) in every mode so users can safely exit full-speed.

### Patch 4/4: `platform/x86: lenovo-wmi-gamezone: Add validated Legion DMI quirks`

- **Target:** `drivers/platform/x86/lenovo/wmi-gamezone.c`
- **Purpose:** Add hardware-validated Legion DMI entries (`83F5`/Q7CN, `83LU`/Q6CN, `83LY`/QNCN, `83N2`/S2CN, `83DF`/N0CN, `82WK`/KWCN) to the `max-power` / `custom` quirk tables so mainline exposes all five profiles natively without needing `legion_laptop`'s `platform-profile` provider.

---

## Submitting Upstream & Hardware Verification Checklist

Before sending each patch series to `platform-drivers-x86@vger.kernel.org` (CC: Hans de Goede, Ilpo Järvinen, Derek J. Clark, Mark Pearson, `linux-hwmon@vger.kernel.org`):

1. Rebase onto `git://git.kernel.org/pub/scm/linux/kernel/git/pdx86/platform-drivers-x86.git` (`for-next`).
2. Run `scripts/checkpatch.pl --strict` on every commit (0 errors, 0 warnings).
3. Test on real hardware with `legion_laptop` **unloaded**:
   ```bash
   sudo dmesg | grep -i lenovo
   sensors
   cat /sys/class/platform-profile/platform-profile-*/{name,choices,profile}
   ls /sys/class/firmware-attributes/lenovo-wmi-other-*/attributes/
   ```
4. Verify full-speed toggle and level-curve roundtrip (`pwm1_auto_point10_pwm` write → readback → `sensors` RPM change → restore).
5. Include `Tested-by:` tags with exact DMI product name, BIOS version, and EC firmware version.

---

## Legacy Scope (Why `kernel_module/` Remains Optional)

Pre-WMI Legion models (roughly 2020–2022, `ACCESS_METHOD_EC` / `EC2` / `EC3`) lack `WMAB` fan-table methods and require direct ITE EC RAM access. Because mainline `platform-drivers-x86` does not accept unsynchronized raw EC memory writes, `kernel_module/` remains available as an optional module for those legacy models and for LTS distributions running kernels older than 6.17.
