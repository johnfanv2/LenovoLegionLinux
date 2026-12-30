# Fan Control tab

A simple fan and power tab for `legion_gui`, similar to NitroSense on Acer laptops. It is the first tab of the GUI and offers:

- Live CPU, GPU and IC temperatures and the speed of both fans.
- Fan modes:
  - **Auto**: the factory behaviour, where the firmware decides.
  - **Manual**: a fixed speed set with a slider.
  - **Curve**: the presets Quiet, Balanced, Gaming and Aggressive.
  - **Max**: maximum fan speed.
- Power profile selection (Quiet, Balanced, Performance, Max) while the fans are in Auto.
- A battery conservation toggle.

Manual and Curve switch the laptop to the `custom` power mode, because the firmware only follows a user fan curve in that mode. They then write all 10 levels of the curve. While the tab is open:

- If the firmware resets the curve, for example after suspend, the tab writes it again.
- If you change the power mode with Fn+Q, the tab switches back to Auto.

The last choice is saved in `~/.config/legion_linux/easy_fan.json` and applied again when the GUI starts.

Tested on a Legion Pro 5 16IRX8 (82WK, BIOS KWCN54WW) with kernel 7.2.

## Installation of the helper

Changes are applied by a small root helper run through `pkexec`. It only accepts four actions: writing the fan curve levels, toggling maximum fan speed, setting the platform profile and toggling battery conservation. Install it with:

```bash
sudo install -D -m755 extra/easy_fan/legion_fan_helper /usr/local/libexec/legion_fan_helper
sudo install -m644 extra/easy_fan/legion_fan_helper.policy /usr/share/polkit-1/actions/
```

The polkit policy lets the user of the active session run the helper without a password. Without the helper, the tab still shows live readings but cannot apply changes.
