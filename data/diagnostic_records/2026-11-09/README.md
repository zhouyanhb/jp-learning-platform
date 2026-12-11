# 2026-11-09 开发诊断记录归档

这里保存工程文档长期引用的固定诊断证据；不是运行命令的默认输出目录，也不是独立保留集。

- `near-sound-gap-inventory/`：六份开发材料的机械差异清单、目标追溯、运行身份、源码快照和复现驱动。
- `onset-alignment-inventory/`：八份开发材料的 01／02 逐片段计数、分组透视、范围和计数脚本。
- `homophone-review-only-compatibility/`：诊断工具兼容性核对记录，不是纠错有效性证明。
- `archive-manifest.json`：每份文件的原运行路径及 SHA-256；本次仅复制，不修改原始记录。

归档副本的代码脚本仅为复现历史分析保留，不接生产流水线。源码快照包含当时 src/、experiments/ 下 Python 文件，不含完整环境、模型或全部工作树。

文件内部的绝对路径及 output/ 路径保留历史来源含义，不能当作归档相对路径。复现时需要显式提供本机输入；原录音、阶段全文和模型没有复制到这里。日志和原运行产物仍在 output/，不应要求它们随源码发布。

不得覆盖这些固定记录来冒充同一次运行；新运行仍写 output/，如需长期引用，再经核对收录新记录。

结论及限制见 [诊断文档索引](../../../docs/diagnostic-inventory-status-2026-11-09.md)。

后续拒绝候选另存于 [名词框架切分评估](nominal-predicate-candidate-assessment/README.md)，该子目录有独立 manifest，不属于最初32份归档清单。
