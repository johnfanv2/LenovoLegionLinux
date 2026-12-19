# Linux 主线内核迁移与上游化指南

本文档说明 LenovoLegionLinux（LLL）的三层演进架构：在当下与 Linux 主线 `drivers/platform/x86/lenovo/` 驱动零冲突共存，并在剩余 WMI 能力合入主线后，使现代拯救者机型逐步过渡到纯用户态方案。

---

## 架构总览

| 层级 | 范围 | 当前状态 |
|---|---|---|
| **第一层：内核模块无侵入共存** | `kernel_module/legion-laptop.c` | 已实现 |
| **第二层：用户态双后端抽象** | `python/legion_linux/`（`legion.py`、`legion_gui.py`）与 `extra/service/legiond/` | 已实现 |
| **第三层：Linux 主线上游工作** | Linux `drivers/platform/x86/lenovo/`（`platform-driver-x86@vger.kernel.org`） | 上游已有人在做；LLL 负责评审与测试（进展见下文） |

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

## 第三层：上游进展与固件参考（`drivers/platform/x86/lenovo/`）

1.29 万行单体 `legion-laptop.c`（包含面向 2020–2022 老机型的裸 EC RAM `ioremap`/`inb`/`outb` 操作）无法直接合入主线。在 `pdx86` `for-next` 中，`lenovo-wmi-gamezone` 已通过黑名单（`fwbug_list`）为 `profile_support_ver >= 6` 的拯救者本原生开启 `max-power` 与 `custom`。目前仍让现代拯救者用户离不开树外模块的 WMI 能力只剩两项：风扇全速开关和风扇曲线表。

### 当前状态（截至 2026-12-19）

LLL 已就这两项能力在 `platform-driver-x86` 邮件列表发过 RFC（[线程](https://lore.kernel.org/all/179757393008.187073.10858116710642468145@outlook.com/T/)）。两项都已有人在上游开发，因此 **LLL 不再提交自己的补丁系列**，改为评审和测试上游系列，并提供 `kernel_module/legion-laptop.c` 中各 `model_config` 上方的逐固件分析注释。

| 能力 | 上游工作 | 状态 |
|---|---|---|
| hwmon PWM 通道（`pwmX`、`pwmX_enable`） | Rong Zhang，“lenovo-wmi-other: Improve fan reporting and add simulated PWM control” | v2 评审中；下面两项以它为基础 |
| 风扇全速 | Vladyslav Karpenko，“lenovo-wmi-other: Expose fan full speed via pwm1_enable” | 将并入风扇曲线系列 |
| 风扇曲线 | Punnay Sharma，`lenovo-wmi-fan` 系列（先只读，后续再做写入） | 计划在 v7.5-rc1 之后发出 |

维护者在该线程中给出的方向：

- 用 MOF 类名（`LENOVO_FAN_METHOD`、`LENOVO_FAN_TABLE_DATA`）指代 WMI 接口，不用 ACPI 对象名（`WMAB`、`WMAE`）；对象名在不同固件上不保证一致。
- `LENOVO_FAN_TABLE_DATA` 作为新的组件类型加入 `wmi-capdata.c`，与 `LENOVO_FAN_TEST_DATA` 并列。
- Fan Method 驱动注册为 `lenovo-wmi-other` 的组件，而不是独立驱动，使曲线点与 `pwm1`/`pwm1_enable` 位于同一个 hwmon 设备上。
- 风扇表以档位索引为标准单位，其他单位一律视为 quirk。`LENOVO_FAN_TABLE_DATA` 缺失或无效时单位未知，曲线通道保持隐藏，除非 quirk 表项或模块参数指定了单位。
- 档位表由所有风扇共用，因此只暴露 `pwm1_auto_point*`，由它控制全部风扇。
- `pwm1_auto_pointX_pwm` 把每个档位的目标转速映射到 0–255（提议取各风扇的平均值），**不是**映射档位索引。合法档位可能对应 0 RPM，按索引映射是错误的。
- 全速开关为 `pwm1_enable`：`0` = 全速，`2` = 自动控制。

上游尚未定论：

- 在自定义模式之外是否拒绝开启全速，还是一律接受并在文档中说明该限制。
- 写入时是否强制逐点最低档位（见下文）。

对 LLL 的影响：这些接口合入后，第二层用户态需要为全速开关和风扇曲线增加主线后端，其语义与 `legion_laptop` 不同（pwm 值代表转速，而不是 `round(pwm * 10 / 255)` 得到的档位，且没有 `pwm2` 曲线）。这部分尚未实现，应等上游 ABI 定型后再做。`legion_laptop` 自身的 sysfs 行为不变。

### 固件参考：风扇全速

- **WMI 方法块 GUID：** `DC2A8805-3A8C-41BA-A6F7-092E0089CD3B`（Other Method，已由 `lenovo-wmi-other` 绑定）
- **Feature ID：** `LWMI_DEVICE_ID_FAN`（`0x04`）下 feature `0x02`（`0x04020000`），经 `GetFeatureValue`（`17`）/ `SetFeatureValue`（`18`）读写，对应 EC `FNST`/`FFON` 位；是否可用由 `LENOVO_CAPABILITY_DATA_00` 给出。
- **自定义模式限制：** 在自定义模式（`0xFF`）之外，固件接受并保存该位，但风扇转速不变。`legion_laptop` 在自定义模式之外拒绝开启，任何模式下都允许关闭。
- **普遍程度：** `legion-laptop.c` 中有 35 个 `model_config` 条目使用该开关，其中 24 个标记为仅自定义模式生效。其余 11 个并非已确认不受限，只是没有测试过。该限制在少数固件上经真机确认（如 NRCN20WW、Q7CN、QNCN），之后按 AML 相同推广到其他固件。

### 固件参考：`LENOVO_FAN_TABLE_DATA`

- **WMI 数据块 GUID：** `87FB2A6D-D802-48E7-9208-4576C5F5C8D8`
- **用途：** 按（模式、风扇、传感器）给出 10 档 RPM 阶梯表和最小/最大转速边界；档位索引指向的就是这张阶梯表。
- **紧凑结构体布局**（已对照 Legion Zone v3 固件 KWCN、Q7CN、Q6CN、QNCN、S2CN、N0CN、LZCN）：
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
  - 拒绝 `fan_table_len > 10`、转速非单调递增或最大转速为 0 的异常行。
  - 保留前导 0 RPM（风扇停转档），使档位索引 `i + 1` 始终对应 `fan_speed[i]`。例如 T2CN33WW 的档位 1 就是 0 RPM。
- **阶梯表按风扇区分：** 双风扇机型上两张表很接近（KWCN54WW：档位 9 为 4400/4600 RPM，档位 10 为 5400/5400）；三风扇机型上可能相差很大（SMCN19WW：风扇 1 为 1700..5200 RPM，风扇 2 为 1700..5400，第三个小风扇为 1500..6500）。

### 固件参考：`LENOVO_FAN_METHOD`

- **WMI 方法块 GUID：** `92549549-4bde-4f06-ac04-ce8bf898dbaa`
- **方法 ID：**
  - `5`（`Fan_Get_Table`）：入参 `u8 params[2] = { 0, 0 }`（NXCN 等固件要求传入 2 字节 0，其他固件忽略入参）；返回 `fan_table_length` + `u32 fan_speed[10]`。
  - `6`（`Fan_Set_Table`）：入参 64 字节（`0x40`）缓冲区：
    - 字节 `0x00`：`FSTM`（散热模式 ID，自定义模式为 `0xFF`）
    - 字节 `0x01`：`FSID`（`0`；全部风扇共用一张表）
    - 字节 `0x02..0x05`：`FSTL`（表长度）
    - 字节 `0x06 + 2 * i`（`i = 0..9`）：`FSS0..FSS9`（10 个档位值 `1..10`）
- **固件间的差异：**
  - 模式字节在部分固件上会被检查（据上游报告，R3CN44WW 和 LZCN32WW 接受 `1`、`2`、`3`、`0xFF`、`0xE0`），在另一些固件上被忽略（Q7CN 同时忽略模式字节和 `FSID` 字节）。
  - 极客模式（`0xE0`）下，Q7CN 的 `Fan_Get_Table` 返回静态 `1..10` 占位符，而不是实际生效的表。
  - 目前读过的固件中，没有一个通过该接口提供按风扇区分的档位表。
- **热安全相关事实：**
  1. **单位：** Legion Zone v3 固件接受的是 **1..10 档位索引**，不是 0..100 百分比。已读过的 AML（如 Q7CN）直接把字节写入 EC，不做范围检查。LPCN59WW 上的一台 82WM 在某个点被写成 `50` 后约 6 秒硬断电。`legion-laptop.c` 中使用该接口的 38 个 `model_config` 条目里，31 个按档位处理；其余 7 个仍按百分比发送（N2CN 为显式指定，其余沿用驱动的旧默认值），但没有一个被确认确实接受百分比，因此不能作为存在第二种单位的证据。
  2. **逐点最低档位：** `{1, 1, 1, 1, 1, 1, 1, 1, 3, 5}` 是 Lenovo Legion Toolkit 采用的下限（`GodModeControllerV2.GetMinimumFanTableAsync()`）。固件并不强制它，也不清楚它是否来自联想官方软件；全 1 表尚无人测试过。`legion_laptop` 把它作为保守默认值强制执行，并在写入前把未设置（为 0）的点替换为 `1..10`。
  3. **模式与供电：** 自定义风扇表仅在插电且处于自定义模式（`0xFF`）时由 EC 采用。

---

## 在真机上测试上游补丁系列

补丁系列发往 `platform-driver-x86@vger.kernel.org`（维护者：Mark Pearson `<mpearson-lenovo@squebb.ca>`、Derek J. Clark `<derekjohn.clark@gmail.com>`、Rong Zhang `<i@rong.moe>`；pdx86：Hans de Goede `<hansg@kernel.org>`、Ilpo Järvinen `<ilpo.jarvinen@linux.intel.com>`；抄送 `linux-hwmon@vger.kernel.org`）。测试步骤：

1. 在系列声明的基线上应用补丁（例如 `b4 shazam <message-id>`），通常基于 `git://git.kernel.org/pub/scm/linux/kernel/git/pdx86/platform-drivers-x86.git` 的 `for-next` 分支。
2. 在**不加载 `legion_laptop`** 的真机环境下验证：
   ```bash
   sudo dmesg | grep -i lenovo
   sensors
   cat /sys/class/platform-profile/platform-profile-*/{name,choices,profile}
   ls /sys/class/firmware-attributes/lenovo-wmi-other-*/attributes/
   ```
3. 全速开关：在每个电源模式下、分别在插电和电池供电时，向 `pwm1_enable` 先写 `0` 再写 `2`，记录风扇在哪些模式下真正有反应。
4. 风扇曲线（起初为只读）：把 `pwm1_auto_point*` 的值与同一台机器上 `legion_laptop` 报告的档位表及 `fan1_level_rpm_table`/`fan2_level_rpm_table` 阶梯表对照。
5. 在邮件列表上回复 `Tested-by:` 标签，并附上精确的 DMI 产品名、BIOS 版本与 EC 固件版本。

---

## 老机型的长期定位（为何保留可选 `kernel_module/`）

2020–2022 年的无 WMI 老款拯救者（`ACCESS_METHOD_EC` / `EC2` / `EC3`）固件不提供 `LENOVO_FAN_METHOD` 风扇曲线方法，只能直接操作 ITE EC 内存；由于主线 `platform-drivers-x86` 不接收无锁裸写 EC RAM 的方案，`kernel_module/` 将继续作为可选驱动保留，专供这类老机型及 `< 6.17` 旧内核发行版使用。
