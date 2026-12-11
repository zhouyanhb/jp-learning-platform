# 被拒绝的名词框架切分候选

**不可直接应用。** 候选能修复动机文本，但开发材料对照显示其他位置发生不合适切分，已撤回生产改动。

- `development-comparison.json`：八份已登记开发输入的逐句前后方案、保护范围、源输入摘要。
- `builder-before.py`：本轮试改前文件；生产已恢复至这个版本。
- `rejected-candidate-builder.py`、`rejected-candidate.patch`：被拒实现，仅供追溯，不应用到生产。
- `rejected-candidate-tests.py`、`recorded-sentence.json`：候选的正反例和目标夹具，不在当前活动测试中。
- `compare_development_inputs.py`：当时比较驱动，保留原运行路径；依赖当时的隔离候选环境，并非当前生产可运行入口。
- `manifest.json`：身份摘要与拒绝原因；README是后补说明，不在原始文件摘要表中。

详细判断见 [工程说明](../../../../docs/nominal-predicate-boundary-assessment-2026-11-09.md)。无新增听音，无新的保留材料，没有更改最终字幕或模型时间。
