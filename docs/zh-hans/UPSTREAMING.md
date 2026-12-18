# Linux 主线内核迁移与上游化指南

本文档说明 LenovoLegionLinux（LLL）的三层演进架构：在当下与 Linux 主线 `drivers/platform/x86/lenovo/` 驱动零冲突共存，并在剩余 WMI 能力合入主线后，使现代拯救者机型逐步过渡到纯用户态方案。

---

## 架构总览

| 层级 | 范围 | 当前状态 |
|---|---|---|
| **第一层：内核模块无侵入共存** | `kernel_module/legion-laptop.c` | 已实现 |
| **第二层：用户态双后端抽象** | `python/legion_linux/`（`legion.py`、`legion_gui.py`）与 `extra/service/legiond/` | 已实现 |
| **第三层：Linux 主线上游补丁系列** | Linux `drivers/platform/x86/lenovo/`（`platform-driver-x86@vger.kernel.org`） | 见下方补丁规格 |

### 第一层：内核模块无侵入共存

在启用了主线联想 WMI 驱动的内核上（`CONFIG_LENOVO_WMI_GAMEZONE` / `CONFIG_LENOVO_WMI_EVENTS`，Linux 6.17+），`legion_laptop` 自动退居为“补缺层”，不再与主线驱动竞争设备：

1. **确定性加载顺序：** 通过内建 `MODULE_SOFTDEP("pre: ideapad_laptop lenovo_wmi_gamezone lenovo_wmi_other lenovo_wmi_events lenovo_wmi_capdata")`，保证主线驱动总是优先绑定共享 WMI 设备；旧内核上 `modprobe` 会自动忽略不存在的模块，无副作用。
2. **不抢占主线 WMI 设备：**
   - GameZone 方法块（`887B54E3-DDDC-4B2C-8B88-68A26A8835D0`）无事件通知 ID，方法直接按 GUID 调用，因此在启用 `CONFIG_LENOVO_WMI_GAMEZONE`（或机型设置了 `leave_gamezone_wmi_unbound`）时，`legion_wmi_probe()` 直接返回 `-ENODEV` 让给 `lenovo-wmi-gamezone`。
   - 风扇/散热模式事件块（`D320289E-8FEA-41E0-86F9-611D83151B5F`）在启用 `CONFIG_LENOVO_WMI_EVENTS` 时让给 `lenovo-wmi-events`。
   - 兜底参数：`bind_gamezone_wmi=1` 可强制绑定。
3. **`platform-profile` 自动让位：**
   - 在启用 `CONFIG_LENOVO_WMI_GAMEZONE` 且机型使用 WMI GameZone 电源模式时，`legion_laptop` 自动跳过注册重复的 `platform-profile`，避免全局 `/sys/firmware/acpi/platform_profile_choices` 因多 provider 取交集而丢失模式。
   - 纯 EC 老机型与 `< 6.17` 旧内核保持原有注册行为不变。
   - 兜底参数：`enable_platformprofile=0`（强制关闭）或 `force_platformprofile=1`（强制注册）。

### 第二层：用户态双后端抽象

Python 工具集（`legion_cli`、`legion_gui`）与 `legiond` 均优先使用主线标准 sysfs 接口，缺失时自动回退到 `legion_laptop`：

- **电源模式与监听（`PlatformProfileFeature` & `legiond`）：** 扫描 `/sys/class/platform-profile/platform-profile-*/name`，按 `lenovo-wmi-gamezone` → `lenovo-legion` → 其他 class provider → `/sys/firmware/acpi/platform_profile` 顺序匹配。`legion_gui` 和 `legiond` 均监听实际选中的设备文件，不再硬编码旧的全局 ACPI 路径（该路径按设计拒绝 `custom`）。
- **功耗与温度墙（`FirmwareAttributeIntFeature`）：** 优先使用可读的 `/sys/class/firmware-attributes/lenovo-wmi-other*/attributes/<attr>/current_value`（并动态读取 `min_value` / `max_value` / `scalar_increment`），若不存在或返回 `-EINVAL` 则自动回退到 `legion_laptop` 属性：
  - `ppt_pl1_spl` → `cpu_longterm_powerlimit`
  - `ppt_pl2_sppt` → `cpu_shortterm_powerlimit`
  - `ppt_pl3_fppt` → `cpu_peak_powerlimit`
  - `ppt_pl1_apu_spl` → `cpu_apu_sppt_powerlimit`
  - `ppt_cpu_cl` → `cpu_cross_loading_powerlimit`
  - `dgpu_boost_clk` → `gpu_boost_clock`
  - `gpu_nv_ctgp` → `gpu_ctgp_powerlimit`
  - `gpu_nv_ppab` → `gpu_ppab_powerlimit`
  - `gpu_temp` → `gpu_temperature_limit`
- **电池养护与 Fn 锁：** 优先使用 `ideapad_acpi`（`VPC2004:00`），不存在时回退到 `legion_laptop`。

---

## 第三层：Linux 主线上游补丁系列规划（`drivers/platform/x86/lenovo/`）

1.29 万行单体 `legion-laptop.c`（包含面向 2020–2022 老机型的裸 EC RAM `ioremap`/`inb`/`outb` 操作）无法直接合入主线。在 `pdx86` `for-next` 中，`lenovo-wmi-gamezone` 已通过黑名单（`fwbug_list`）为 `profile_support_ver >= 6` 的拯救者本原生开启 `max-power` 与 `custom`。其余规整的 WMI 能力适合拆为 3 个独立小补丁，基于 `linux-platform-drivers-x86` 的 `for-next` 分支提交：

### 补丁 1/3：`platform/x86: lenovo-wmi-other: Add fan full-speed toggle via hwmon`

- **目标文件：** `drivers/platform/x86/lenovo/wmi-other.c`
- **WMI 方法块 GUID：** `DC2A8805-3A8C-41BA-A6F7-092E0089CD3B`（`WMAE`，已由 `lenovo-wmi-other` 绑定）
- **Feature ID：** `LWMI_DEVICE_ID_FAN`（`0x04`）下 feature `0x02`（`0x04020000`，经 WMAE 方法 `17`/`18` 读写 EC `FNST`/`FFON` 位），由 `LENOVO_CAPABILITY_DATA_00`（`lwmi_cd00_get_data`）门控可见性。
- **建议 `hwmon` ABI：**
  - `pwm1_enable`：`0` = 开启风扇全速，`2` = 恢复 EC 自动温控。
  - 在要求自定义模式的固件上仅允许在自定义模式（`0xFF`）开启 `0`，但在所有模式下均允许写 `2` 关闭全速，确保用户可随时安全退出。

### 补丁 2/3：`platform/x86: lenovo-wmi-capdata: Add LENOVO_FAN_TABLE_DATA support`

- **目标文件：** `drivers/platform/x86/lenovo/wmi-capdata.c` 与 `wmi-capdata.h`
- **WMI 数据块 GUID：** `87FB2A6D-D802-48E7-9208-4576C5F5C8D8`（`LENOVO_FAN_TABLE_DATA`）
- **目标：** 解析固件按（模式、风扇、传感器）给出的 10 档 RPM 阶梯表和最小/最大转速边界，供风扇曲线写入校验和用户态换算使用。
- **紧凑结构体布局**（已在 Legion Zone v3 固件 KWCN、Q7CN、Q6CN、QNCN、S2CN、N0CN、LZCN 验证）：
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
- **模式映射与校验不变量：**
  - 标准模式直接对应 GameZone 模式 ID（`1` 安静、`2` 均衡、`3` 野兽）。
  - Legion Zone 固件把自定义模式行编码为 `0x100`（对应 GameZone `0xFF`），极客模式行编码为 `0xE1`（对应 `0xE0`）。
  - 传感器 ID：`0x01` 机身/IC、`0x04` CPU、`0x05` GPU（部分机型如 83F5/Q7CN 的风扇 1 需取 `0x01` 行）。
  - 拒绝 `fan_table_len > 10`、转速非单调递增或最大转速为 0 的异常行；保留前导 0 RPM（风扇停转档），避免档位索引偏移。

### 补丁 3/3：`platform/x86: lenovo-wmi-other: Add WMI fan curve control via hwmon`

- **目标文件：** `drivers/platform/x86/lenovo/wmi-other.c`（或独立组件 `wmi-fan.c` 绑定 `WMAB`）
- **WMI 方法块 GUID：** `92549549-4bde-4f06-ac04-ce8bf898dbaa`（`LENOVO_FAN_METHOD`，`WMAB`）
- **方法 ID：**
  - `0x06`（`Fan_Get_Table`）：入参 `u8 params[2] = { 0, 0 }`（NXCN 等固件要求传入 2 字节 0）；返回 `fan_table_length` + `u32 fan_speed[10]`。
  - `0x05`（`Fan_Set_Table`）：入参 64 字节（`0x40`）缓冲区：
    - 字节 `0x00`：`FSTM`（散热模式 ID，自定义模式为 `0xFF`）
    - 字节 `0x01`：`FSID`（`0` 表示全部风扇共用一张表）
    - 字节 `0x02..0x05`：`FSTL`（表长度）
    - 字节 `0x06 + 2 * i`（`i = 0..9`）：`FSS0..FSS9`（10 个档位值 `1..10`）
- **关键热安全约束（必须在内核内强制校验）：**
  1. **单位安全：** Legion Zone v3 固件接受的是 **1..10 档位索引**，不是 0..100 百分比；往档位型固件写入 `100` 会触发硬断电（已在 LPCN59WW / Q7CN 确认）。只对具备有效 `LENOVO_FAN_TABLE_DATA` 或经验证白名单的固件开放写入。
  2. **逐点最低档位下限：** 强制下限 `{1, 1, 1, 1, 1, 1, 1, 1, 3, 5}`（低于下限返回 `-EOPNOTSUPP`），全零未初始化表先以 `{1..10}` 填充再写入。
  3. **模式与供电限制：** 仅插电自定义模式（`0xFF`）生效；极客模式（`0xE0`）下 `Fan_Get_Table` 仅返回静态 `1..10` 占位符，应拒绝或提示。
- **建议 `hwmon` ABI：**
  - `pwm1_auto_point[1-10]_pwm`（0–255 经 `DIV_ROUND_CLOSEST(pwm * 10, 255)` 映射到档位 `1..10`），并同步补充 `Documentation/ABI/testing/sysfs-class-hwmon-lenovo-wmi`。

---

## 上游提交流程与真机验证清单

向 `platform-driver-x86@vger.kernel.org`（维护者：Mark Pearson `<mpearson-lenovo@squebb.ca>`、Derek J. Clark `<derekjohn.clark@gmail.com>`、Rong Zhang `<i@rong.moe>`；pdx86：Hans de Goede `<hansg@kernel.org>`、Ilpo Järvinen `<ilpo.jarvinen@linux.intel.com>`；抄送 `linux-hwmon@vger.kernel.org`）发信前：

1. 基于 `git://git.kernel.org/pub/scm/linux/kernel/git/pdx86/platform-drivers-x86.git` 的 `for-next` 分支变基。
2. 每个 commit 通过 `scripts/checkpatch.pl --strict`（0 errors, 0 warnings）。
3. 在**不加载 `legion_laptop`** 的真机环境下验证：
   ```bash
   sudo dmesg | grep -i lenovo
   sensors
   cat /sys/class/platform-profile/platform-profile-*/{name,choices,profile}
   ls /sys/class/firmware-attributes/lenovo-wmi-other-*/attributes/
   ```
4. 验证全速开关与风扇档位写入回读（写 `pwm1_auto_point10_pwm` → 回读校验 → 观察 `sensors` 转速变化 → 恢复默认）。
5. 附上包含精确 DMI 产品名、BIOS 版本与 EC 固件版本的 `Tested-by:` 标签。

---

## 老机型的长期定位（为何保留可选 `kernel_module/`）

2020–2022 年的无 WMI 老款拯救者（`ACCESS_METHOD_EC` / `EC2` / `EC3`）固件不提供 `WMAB` 风扇曲线方法，只能直接操作 ITE EC 内存；由于主线 `platform-drivers-x86` 不接收无锁裸写 EC RAM 的方案，`kernel_module/` 将继续作为可选驱动保留，专供这类老机型及 `< 6.17` 旧内核发行版使用。
