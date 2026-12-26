# 使用指南

**你必须永久安装内核模块（见[永久安装说明](installation.md#永久安装说明)），否则每次重启后都需要手动重新加载内核模块**

## 温度与风扇监控

温度和风扇转速可以在任何监控这些参数的图形化工具中显示，例如 psensor。你需要先安装它，然后运行：

```bash
psensor
```

<p align="center">
    <img height="450" style="float: center;" src="../assets/psensor.png" alt="psensor">
</p>

## 使用 Python GUI 更改和设置自定义风扇曲线

对于支持传感器但不支持自定义风扇曲线的机型，GUI 启动时会跳过风扇曲线读取，
并禁用风扇曲线的读取和应用按钮。仍可在“Other Options”中使用机型支持的设置。

以 root 身份启动 GUI

```bash
# 在 LenovoLegionLinux 文件夹下运行
sudo python/legion_linux/legion_linux/legion_gui.py
```

<p align="center">
    <img height="650" style="float: center;" src="../assets/fancurve_gui.jpg" alt="风扇曲线表格及交互式预览（示例数据）">
</p>

截图使用的是示例数据，并非硬件回读。

- 点击 `Read from HW` 可以读取并显示保存在硬件中的当前风扇曲线。
- 如果内核模块已加载，启动时会自动读取当前风扇曲线；否则曲线初始为空，`Read from HW` 按钮不可用。
- 当电源模式在外部发生变化（例如按下 Fn+Q）且 `legiond` 正在运行时，GUI 会在守护进程应用新模式对应的预设后重新读取风扇曲线，避免表格数据过时。该刷新操作只读；当表格中存在未保存的修改时会跳过。可在 `Automation` 标签页中通过 `Refresh Fan Curve when the Power Mode Changes` 选项关闭。
- 你可以编辑风扇曲线的各项数值。只有点击 `Apply to HW` 后，修改才会写入硬件并生效。
- 表格上方的预览会随输入实时更新。蓝/橙色线分别表示风扇 1/2 转速；支持设置温度的机型会用半透明区间显示 CPU/GPU 温度下限和上限（回差区间），温度轴每隔 5°C 显示刻度。只能设置转速的机型以曲线点编号为横轴，不虚构温度；WMI 等级曲线以固件等级为纵轴，不使用猜测的线性 RPM 换算。
- 纵向拖动实心点修改转速，横向拖动时 CPU/GPU 温度上下限一起移动（保持回差宽度）；拖动半透明区间左端的小方块可单独修改温度下限。仅支持温度上限的机型，横向拖动只修改上限。悬停可查看具体转速和温度，拖动时按 Esc 可恢复原值。共享等级机型只绘制两台风扇共用的一条曲线；悬停提示显示各自的 RPM。等级曲线会依固件 RPM 表吸附并遵守每个点的最低等级；不可写字段和标有叉号的空心尾部填充点不能拖动。遵守硬件支持的点数（最多 10 个）。应用前请检查表格数值。
- 点击 `Apply to HW` 可将当前显示的风扇曲线写入硬件并激活。
- 你可以将风扇曲线保存为预设或从预设加载。通过下拉菜单选择预设，然后点击 `Load from Preset` 或 `Save to preset`。
- 加载预设只会显示内容，必须点击 `Apply to HW` 才会激活到硬件。
- 预设以 yaml 文件的形式保存在 `/root/.config/legion_linux/`，你也可以手动编辑这些文件。
- 风扇曲线点的数量依据电源模式而定。未激活的点当前显示为 `0`。
- 锁定风扇控制器：启用后会冻结当前风扇转速和用于控制风扇的温度。

异常情况：

- 显示错误或所有值为 `0`：内核模块未加载或未安装（见[安装](installation.md)）或不兼容（请进行[手动测试](initial-testing.md)）。
- 使用 `Write to HW` 写入硬件时某个值被拒绝：说明该值超出硬件允许范围。

## 使用 Python CLI 更改和设置自定义风扇曲线

你也可以通过 CLI 程序实现和 GUI 相同的功能，并可访问相同的预设。

```bash
# 在 LenovoLegionLinux 文件夹下运行
sudo python/legion_linux/legion_linux/legion_cli.py
```

```text
usage: legion_cli.py [-h] {fancurve-write-preset-to-hw,fancurve-write-hw-to-preset,fancurve-write-file-to-hw,fancurve-write-hw-to-file} ...

Legion CLI

options:
  -h, --help            显示帮助信息并退出

子命令:
  {fancurve-write-preset-to-hw,fancurve-write-hw-to-preset,fancurve-write-file-to-hw,fancurve-write-hw-to-file}
    fancurve-write-preset-to-hw
                        将预设中的风扇曲线写入硬件
    fancurve-write-hw-to-preset
                        将硬件中的风扇曲线写入预设
    fancurve-write-file-to-hw
                        将文件中的风扇曲线写入硬件
    fancurve-write-hw-to-file
                        将硬件中的风扇曲线写入文件
```

注意事项：

- **如果你想重置风扇曲线，只需按下 Ctrl+Q 或 Fn+Q 切换电源模式，或重启系统即可恢复固件默认。**
- 更换电源模式、挂起或重启时，硬件会重置风扇曲线；可以通过 GUI/CLI 重新应用（或启用 `legiond` 自动应用预设）。

---

## 通过软件更改电源模式

要使用此功能，必须永久安装内核模块（见[永久安装说明](installation.md#永久安装说明)）。或者，在重新加载内核模块后，重启电源守护进程（Ubuntu 下为 `systemctl restart power-profiles-daemon.service`）。

### 使用 GUI 修改/控制

通过 GUI，可以在标有 `Power mode/platform profile` 的框中选择当前电源模式。下拉框优先使用 `legion_laptop` 自己的 platform profile（只有它在受支持机型上提供 `custom`/`max-power`）；如果模块未加载，则回退到其他已注册的 platform-profile 提供方（例如 `ideapad-laptop`），仍然可以切换电源模式。

### 使用小部件修改/控制

在 Ubuntu/Gnome 中，进入 `设置->电源->电源模式/节能选项` 或使用右上角的小程序进行切换。

<p align="center">
    <img height="450" style="float: center;" src="../assets/powermode.png" alt="psensor">
</p>

自动切换电源模式可以在发行版的设置中更改（如 Ubuntu）。

### 使用 CLI 修改

```bash
# 列出所有配置文件（power-saver = 静音 = 蓝色）
powerprofilesctl list

#   performance:
#     Driver:     platform_profile
#     Degraded:   no

#   balanced:
#     Driver:     platform_profile

# * power-saver:
#     Driver:     platform_profile

# 设置某个配置，例如 power-saver=静音
powerprofilesctl set power-saver
# 或平衡
powerprofilesctl set balanced
# 或高性能
powerprofilesctl set performance
```

你也可以用更底层的方式直接访问：

```bash
# 查看当前配置
cat /sys/firmware/acpi/platform_profile

# 列出本机可用的配置
cat /sys/firmware/acpi/platform_profile_choices

# 更改当前配置（需要ROOT权限），例如 low-power、balanced 或 performance
# low-power = 节能
echo low-power > /sys/firmware/acpi/platform_profile
# 或平衡
echo balanced > /sys/firmware/acpi/platform_profile
# 或高性能
echo performance > /sys/firmware/acpi/platform_profile
# 自定义模式：该文件拒绝 custom，见下文“自定义电源模式”
```

### 自定义电源模式

如果你的机型支持自定义电源模式，可以：

- 进入自定义电源模式
- LED 会变为粉色/紫色
- 可自定义 CPU/GPU 的加速和 TGP 设置

你可以在 GUI 中选择 "Custom Mode" 进入自定义模式。或者，在内核 6.14 或更高版本上，也可以用命令行切换。旧的 `/sys/firmware/acpi/platform_profile` 文件拒绝 `custom`，因此请将 `custom` 写入 `choices` 中包含 `custom` 的 platform-profile 设备的 `profile` 文件：

```bash
# 显示每个 platform-profile 设备的名称和可选模式
grep . /sys/class/platform-profile/platform-profile-*/name /sys/class/platform-profile/platform-profile-*/choices
# 将 custom 写入该设备（需要ROOT权限）；请把 platform-profile-0 换成上面找到的设备
echo custom > /sys/class/platform-profile/platform-profile-0/profile
```

列出 `custom` 的设备通常名为 `lenovo-legion`。如果以 `enable_platformprofile=0` 加载 `legion_laptop`，它不会注册 platform-profile 设备；此时如果出现 `lenovo-wmi-gamezone` 设备且其 `choices` 包含 `custom`，请使用该设备（见[常见问题](faq.md#我不用-gnome如何获得切换电源模式的漂亮小部件)）。

遗憾的是，目前 `power-profile-deamon` 或 `powerprofilesctl` 还不支持该模式。

## 显卡模式

`legion_cli graphics-mode choices` 列出固件报告支持的模式。
`legion_cli graphics-mode status` 显示当前模式、待执行的切换以及 NVIDIA 设备是否仍连接。

运行 `sudo legion_cli graphics-mode set hybrid` 选择混合模式，也可以用
`set discrete` 选择独显模式。内置屏幕的显卡线路切换在重启后生效。

在 Legion Slim 7 16APH8（82Y4）上，处于混合模式时可运行
`sudo legion_cli graphics-mode switch-integrated-live` 尝试在当前桌面会话中实时切换到纯核显模式。
该命令会请求桌面环境释放 NVIDIA 显示设备、渲染节点及 HDMI 音频声卡（通过 NVIDIA 输出的音频可能会停止），
并在请求固件断开 NVIDIA 前检查活动显示器、已打开的显卡/音频设备文件及 GPU 休眠状态。如果仍有进程占用设备文件，
错误信息会列出 `lsof` 检测到的进程与设备；若已启用启动服务且该服务可调用 `lsof`，命令还会自动预约在下次启动时完成切换。
若本次实时切换受阻，固件将保持混合模式，并重新向桌面环境通告这些设备。

若希望直接预约在重启时切换，可从桌面运行
`sudo legion_cli graphics-mode set hybrid-igpu-only`，然后重启。CLI 会保存请求，
启动单元会在登录前应用该模式。运行 `sudo legion_cli graphics-mode set hybrid`
可以取消待执行的切换。

如果希望每次开机都默认进入纯核显模式（即使在本次会话中切回了混合模式），可运行
`sudo legion_cli graphics-mode boot-default hybrid-igpu-only`。运行
`sudo legion_cli graphics-mode boot-default keep` 可恢复为保留上次使用的模式。
该默认策略仅在系统启动时（`LEGION_GRAPHICS_APPLY_TRIGGER=boot`）于登录前生效，
休眠恢复时不会强行切换当前会话的模式，也会跳过独显直连模式。

[systemd 单元](../../extra/service/legion-graphics.service)会在启动时运行
`legion_cli graphics-mode apply`。它会等待 NVIDIA 进入 D3cold，并通过 `lsof`
检查设备文件的占用情况，再请求固件断开 NVIDIA。如果 NVIDIA 在后续启动时重新出现，
该单元会重新应用已保存的纯核显模式。模式列表也会显示 Hybrid Auto；交流电源状态变化时，
固件可能请求断开独显，因此 CLI 暂缓提供此模式的切换。

如果系统全局安装了 `legion_cli` 和 `lsof`，可以从源码目录安装启动单元与休眠钩子并在下次启动时生效：

```bash
sudo install -m 644 extra/service/legion-graphics.service /etc/systemd/system/
sudo install -m 755 python/legion_linux/legion_linux/legion-graphics-sleep /etc/systemd/system-sleep/legion-graphics
sudo systemctl enable legion-graphics.service
```

systemd 会等命令完成或超时后启动登录界面，休眠钩子则会在休眠恢复解冻用户会话前重新断开 NVIDIA。
在 NixOS 上，请将 `legion_cli` 和 `lsof` 加入 `environment.systemPackages`，让单元能够找到它们。

也可以在终端运行 `sudo legion_cli graphics-mode boot-support enable`，由 CLI 直接安装并管理
启动单元与休眠恢复钩子。将 `enable` 换成 `disable` 即可移除 CLI 管理的配置。移除最后一份已启用的
启动支持时，CLI 会清除待执行的显卡切换与默认启动策略。

## 启用或禁用迷你风扇曲线

如果笔记本长时间保持低温，嵌入式控制器（EC）可能会切换到内置的 4 节点“迷你风扇曲线”（此时 `auto_points_size` 变为 4，且 `/sys/kernel/debug/legion/fancurve` 显示 `EC minifancurve on cool: true`）。如果你希望在低温下也始终保持完整的自定义风扇曲线，请禁用迷你风扇曲线。并非所有机型都支持此功能（不支持的机型会隐藏 `minifancurve`，或在运行 `cat /sys/kernel/debug/legion/fancurve` 时报告错误）。

在 GUI 中，通过勾选或取消勾选 `Minifancurve if too cold` 并点击 `Apply to HW` 即可启用或禁用迷你风扇曲线（如果启用了 `legiond` 自动切换预设，也请在取消勾选后重新保存到对应预设）。

---

## Lenovo Legion Linux 守护进程（legiond）

LLL 守护进程（`legiond`）是一个无 systemd 依赖的小型 C 程序（见 [extra/service/legiond](../../extra/service/legiond/)），提供 **systemd**、**OpenRC**、**runit** 和 **dinit** 的服务文件与 GUI 集成支持。  
如果你是手动安装 LLL（不是通过包管理器），需要自行编译 `legiond`（在 [extra/service/legiond](../../extra/service/legiond/) 目录下运行 `make`，依赖 `libinih`），并手动安装二进制文件、service 文件和示例配置 —— 具体步骤见 [README.org](../../extra/service/legiond/README.org)。

该守护进程可以根据电源模式和是否插电，自动切换 GUI 中设定的风扇曲线配置文件。  
可用的配置文件如下：

- quiet-battery - 电池供电下安静模式风扇配置
- balanced-battery - 电池供电下平衡模式风扇配置
- balanced-performance-battery - 电池供电下自定义模式风扇配置
- performance-battery - 电池供电下高性能模式风扇配置
- quiet-ac - 充电器供电下安静模式风扇配置
- balanced-ac - 充电器供电下平衡模式风扇配置
- balanced-performance-ac - 充电器供电下自定义模式风扇配置
- performance-ac - 充电器供电下高性能模式风扇配置
- extreme-ac - 充电器供电下极致模式风扇配置

示例配置文件在 [这里](../../extra/service/profiles)，也可以通过 GUI 便捷设置：

1. 先设置你想要的 `Fan Curve`
2. 在 `Fancurve Preset` 选择上述某个配置文件，然后点击 `Save to Preset`（会要求输入密码）
3. 依次设置好所有配置文件
4. 进入 `Automation` 标签，启用 `Lenovo Legion Laptop Support Daemon Enable` 选项

`legiond` 服务还支持通过编辑 `/etc/legion_linux/legiond.ini`（即 [legiond.ini](../../extra/service/legiond.ini)）激活以下附加功能：

- cpu_control - 启用 AMD 下的 RyzenADJ 或 Intel 的降压功能，根据电源模式自定义 CPU 设置
  - bat_bp - 电池自定义模式下 CPU 设置
  - ac_bp - 充电器自定义模式下 CPU 设置
  - bat_q - 电池安静模式下 CPU 设置
  - ac_q - 充电器安静模式下 CPU 设置
  - bat_b - 电池平衡模式下 CPU 设置
  - ac_b - 充电器平衡模式下 CPU 设置
  - ac_p - 充电器高性能模式下 CPU 设置
- gpu_control:
  - nvidia - 使用 `nvidia-smi -pl` 命令调整 NVIDIA GPU 的 TDP（仅支持驱动 525 及以下）
  - radeon - 使用 `rocm-smi --setpoweroverdrive` 命令调整 Radeon GPU 的 TDP

    - tdp_bat_bp - 电池自定义模式下 GPU TDP
    - tdp_ac_bp - 充电器自定义模式下 GPU TDP
    - tdp_bat_q - 电池安静模式下 GPU TDP
    - tdp_ac_q - 充电器安静模式下 GPU TDP
    - tdp_bat_b - 电池平衡模式下 GPU TDP
    - tdp_ac_b - 充电器平衡模式下 GPU TDP
    - tdp_ac_p - 充电器高性能模式下 GPU TDP
  - 注意：`legiond.ini` 文件中的默认值来自 RTX 3070

注意：`legiond` 现在通过 inotify 直接监听电源状态/电源配置的变化，不再依赖 `acpid.service`。  
如果你的 CPU 调优经常被重置为默认值，请启用 `legiond-cpuset.timer`（systemd）或 `legiond-cpuset` 服务（OpenRC / runit / dinit）来覆盖它。

详细见 [README.org](../../extra/service/legiond/README.org)

---

## 解除固件风扇转速上限（fan unlock）

在受支持的机型上，固件会将风扇最大转速限制在硬件实际能力之下。`fan_unlock` sysfs 属性可以解除该限制。它仅在经过验证的机型/BIOS 组合上暴露（见 `kernel_module/legion-laptop.c` 中的 `has_fan_unlock` 白名单）；在 Legion Pro 7 16IRX8H（BIOS KWCN54WW）上可将上限从约 4400 RPM 提升至约 7100 RPM，在 IdeaPad Gaming 3 15IMH05（BIOS EGCN34WW/EGCN41WW）上可将双风扇提升至约 6100–6900 RPM（使用驱动缓存状态读回，关闭后约 2–4.5 分钟平滑回落）。在 Legion Y530-15ICH（BIOS 8JCN56WW）上，同一固件调用用于切换 Fn+Q 的“极速散热”模式（双风扇约 4000 RPM）；该机型的 `fan_unlock` 读取的是固件实时状态，因此通过 Fn+Q 切换也会被反映出来。

```bash
# 查看状态 / 启用 / 禁用
sudo legion_cli fan-unlock-status
sudo legion_cli fan-unlock-enable
sudo legion_cli fan-unlock-disable

# 或直接通过 sysfs
cat /sys/module/legion_laptop/drivers/platform:legion/PNP0C09:00/fan_unlock
```

---

## 锁定与解锁风扇控制器和风扇转速

你可以锁定当前风扇转速。锁定后，风扇转速将保持不变，不会再随温度变化。如果你想在游戏时保持高转速，可以使用此功能，但不建议一直保持锁定。如果风扇控制器被 Windows 工具等意外锁定，你也可以解锁。风扇控制器被锁定时，温度传感器数据也不会更新。

在 GUI 中，勾选 `Lock fan controller` 并点击 `Apply to HW` 即可锁定风扇控制器。

---

## 设置风扇为最大转速

风扇可以设置为最大转速（极致散热/清灰模式），此时温度不会影响转速。请勿长时间开启此模式，否则可能加速风扇损耗。

在 GUI 中，勾选 `Set speed to maximum fan speed` 并点击 `Apply to HW` 即可。

注意：目前并非所有机型都支持此功能。

---

## 设置电池养护模式以延长电池寿命（接入电源时）

可以开启电池养护模式。开启后，插电时电池将不会持续充电，而是保持电量在 50% 左右，据说可延长电池寿命。

在 GUI 中，勾选 `Battery conservation` 即可开启（更改会立即生效）。

电池保护模式与快速充电互斥：开启电池保护模式（`battery_conservation`）时会先关闭快速充电；开启快速充电时固件会关闭电池保护模式。关闭电池保护模式后快速充电保持关闭。

---

## 切换 Fn 锁，使 F1-F12 键可直接调用特殊功能

你可以锁定 Fn 键，方法是同时按下 Fn+Esc（部分型号 Esc 键灯会同步点亮/熄灭）。开启后，F1-F12 键无需 Fn 也能直接调用如调节音量等特殊功能。

在 GUI 中，勾选或取消 `Fn Lock` 即可（更改会立即生效）。

---

## 启用/禁用触控板

你可以通过 Fn+F10（或类似组合）开启或关闭触控板。

在 GUI 中，勾选或取消 `Touch Pad Enabled` 即可（更改会立即生效）。

## 键盘背光

- 4 区 RGB 背光：请使用 https://github.com/4JX/L5P-Keyboard-RGB
- 白色背光的开/关或开/中/高三档：本软件支持，也可以通过所有 Linux 下的 LED 控制程序进行控制
