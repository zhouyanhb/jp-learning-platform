# 显示回归对账的固定证据

- `builder-before.py`：本轮生产修改前的构建器源码，不是当前可替换版本。
- `fixture-before.json`：修改前的夹具预期，保留历史而非覆盖。
- `verification.json`：逐项改前／改后方案、夹具理由、测试范围和未处理局限。
- `development-comparison.json`：八份既有开发输入的前后构建方案对照，2886句无变化。
- `compare_development_inputs.py`：原比较驱动，保留执行时路径；复现需当时输入和依赖。不是通用新工具或生产入口。

原先7失败，本轮在两个组合中复现5；另2项原样通过，未修改其断言，不声称已解释此前失败原因。152相关测试通过不是全套测试通过。

没有新录音、听音或对齐推理。源路径和历史配置限制仍适用，不作为独立检验。

[工程说明](../../../../docs/display-regression-reconciliation-2026-11-09.md)。
