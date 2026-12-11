
## What's Changed in v0.1.11 - 2026-12-11

> **7 commits** by **1 contributors** — thanks everyone! 🎉


### 🚀 Features

* support AC fallback limits, MSR RAPL raise, and single-sensor double targets *(legiond)* by @st0nie in [1e2e56e](https://github.com/johnfanv2/LenovoLegionLinux/commit/1e2e56ecfa4273bc4e0a557d2e9f1ace91208c22)
* add OpenRC, runit, and dinit support for legiond *(service)* by @st0nie in [f54e387](https://github.com/johnfanv2/LenovoLegionLinux/commit/f54e387d278381323ed385e6143f052ea47d2626)
* enable fan_unlock and EC2 fan curve read on EGCN *(kernel)* by @st0nie in [54d57d6](https://github.com/johnfanv2/LenovoLegionLinux/commit/54d57d66db3496d24a86b4f8a843725f214f2bf9)
* add IdeaPad Gaming 3 15IMH05 (EGCN) support *(kernel)* by @st0nie in [9540f4b](https://github.com/johnfanv2/LenovoLegionLinux/commit/9540f4b3e7def32de80e1fc458df8e2f85bb145c)

### 🐛 Bug Fixes

* re-attach inotify watches after module reload *(legiond)* by @st0nie in [3500226](https://github.com/johnfanv2/LenovoLegionLinux/commit/3500226f8c10edeffc121c70412f4a468849b21e)

### 📖 Documentation

* record EGCN41WW fan_unlock and EC2 read-only write results *(egcn)* by @st0nie in [305b8ec](https://github.com/johnfanv2/LenovoLegionLinux/commit/305b8ecc575a8dad5c80bae1f0a4fcf9d593338a)

### 🧪 Tests

* update EGCN assertions for fan_unlock and EC2 fancurve *(kernel)* by @st0nie in [03f6ee5](https://github.com/johnfanv2/LenovoLegionLinux/commit/03f6ee5b660b08b6f244c1253687b8aa3f51086c)
## ❤️ Contributors

Thanks to @st0nie for making this release possible!


**Full Changelog**: https://github.com/johnfanv2/LenovoLegionLinux/compare/v0.1.10...v0.1.11

