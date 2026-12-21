
## What's Changed in v0.2.0 - 2026-12-21

> **16 commits** by **5 contributors** — thanks everyone! 🎉


### 🚀 Features

* resolve mainline lenovo-wmi-gamezone platform-profile path *(legiond)* by @st0nie in [061c5f1](https://github.com/johnfanv2/LenovoLegionLinux/commit/061c5f1301e1896ba26ebc6c15935d06a2da99a6)
* prefer mainline lenovo-wmi platform-profile and firmware-attributes *(python)* by @st0nie in [6ae558b](https://github.com/johnfanv2/LenovoLegionLinux/commit/6ae558bf5771d0cdd4536915dc7a24015a1e28f8)
* auto-yield GameZone WMI and platform-profile to mainline lenovo-wmi *(kernel)* by @st0nie in [06751ce](https://github.com/johnfanv2/LenovoLegionLinux/commit/06751cecaba4c6f10133632e266fead1617aee05)

### 🐛 Bug Fixes

* add support for Legion 15IPH11 (83RW, T4CN) *(kernel)* by @littlebuzzybee in [e63ac5f](https://github.com/johnfanv2/LenovoLegionLinux/commit/e63ac5f4a686da516ff01dfc352ca8a7dacebed9) / [#698](https://github.com/johnfanv2/LenovoLegionLinux/pull/698)
* skip platform_profile_notify when no profile device exists *(kernel)* in [f092c3a](https://github.com/johnfanv2/LenovoLegionLinux/commit/f092c3af3f4e08fd9dc404ab8fbd8c4cfd294f30) / [#697](https://github.com/johnfanv2/LenovoLegionLinux/pull/697)
* scale fan value by fan max for 83DG *(smartfan)* by @aptitudepi in [eaf8aae](https://github.com/johnfanv2/LenovoLegionLinux/commit/eaf8aaeaa6df2375145cd215ca4985e287892c52) / [#689](https://github.com/johnfanv2/LenovoLegionLinux/pull/689)
* read GPU temperature via legion_hwmon *(smartfan)* by @aptitudepi in [a997593](https://github.com/johnfanv2/LenovoLegionLinux/commit/a9975934835662c8c6de56877ba1affac8243849)
* hide bogus fan1_target/fan2_target on NMCN *(kernel)* by @aptitudepi in [b2da200](https://github.com/johnfanv2/LenovoLegionLinux/commit/b2da2001246204e6c8de8de77d5dcfbcf91cea93) / [#693](https://github.com/johnfanv2/LenovoLegionLinux/pull/693)
* treat the Legion Y7000P IRX10 (S9CN) fan table as levels *(kernel)* by @st0nie in [dee94c8](https://github.com/johnfanv2/LenovoLegionLinux/commit/dee94c8911e1e239a6e7be213cc5a7ba56b2dcc1)
* dispatch BoolFileFeature.set_str_value through set() *(python)* by @st0nie in [cae1dfc](https://github.com/johnfanv2/LenovoLegionLinux/commit/cae1dfcfe8a078defdf4d0265442bc4d4199050e)
* fall back to fan1_speed in read_fan_curve when fan2 ladder is absent *(python)* by @st0nie in [f980fa5](https://github.com/johnfanv2/LenovoLegionLinux/commit/f980fa51a90e66ff0a7b37cf970f43f9e6226683)
* match upstream lenovo-wmi-other attribute names and MAINTAINERS *(python,docs)* by @st0nie in [031ba66](https://github.com/johnfanv2/LenovoLegionLinux/commit/031ba66f9433dd3a871fb4bb64d4ec5d03b07977)
* treat the LOQ 15IAX9E (Q8CN) fan table as levels *(kernel)* in [16982ef](https://github.com/johnfanv2/LenovoLegionLinux/commit/16982ef197465b4732b3114ca7f7b1cbcf0bd91d) / [#682](https://github.com/johnfanv2/LenovoLegionLinux/pull/682)

### 📖 Documentation

* update upstreaming guide after the pdx86 RFC feedback by @st0nie in [a181faa](https://github.com/johnfanv2/LenovoLegionLinux/commit/a181faae22d2d01999d961af5bed8cafa98e1d32)
* add mainline migration guide and update coexistence FAQ by @st0nie in [480725d](https://github.com/johnfanv2/LenovoLegionLinux/commit/480725db69e76b936b77ab3f128bad83b35a3722)
* use the driver's platform profile names in the power mode guides by @ZainnQureshii in [766e025](https://github.com/johnfanv2/LenovoLegionLinux/commit/766e0259fc0769623abfe0c14fbfd50afe0c89a9) / [#684](https://github.com/johnfanv2/LenovoLegionLinux/pull/684)

## ✨ New Contributors

* @littlebuzzybee made their first contribution in [#698](https://github.com/johnfanv2/LenovoLegionLinux/pull/698)
* @aptitudepi made their first contribution in [#689](https://github.com/johnfanv2/LenovoLegionLinux/pull/689)
* @ZainnQureshii made their first contribution in [#684](https://github.com/johnfanv2/LenovoLegionLinux/pull/684)

## ❤️ Contributors

Thanks to @littlebuzzybee, @, @aptitudepi, @st0nie, @ZainnQureshii for making this release possible!


**Full Changelog**: https://github.com/johnfanv2/LenovoLegionLinux/compare/v0.1.11...v0.2.0

