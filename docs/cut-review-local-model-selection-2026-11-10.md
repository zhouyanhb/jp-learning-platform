# 当前切点复核：候选模型选择

2026-11-10。用户明确选择现有14B文件作为本轮候选模型。**只确认候选文件，不授权加载、试跑或正式复核；试验尚未冻结。**

- 文件：`/Users/vicky/code/language/jp-learning-platform/models/Qwen2.5-14B-Instruct-Q4_K_M.gguf`
- 文件大小：8988110624 bytes
- 本地SHA-256：`5ad529ff2b1b192f31c8a638fe8756a0c628904e2ded797c11f9194216976973`
- 摘要来源：[静态资源盘点](../data/diagnostic_records/2026-11-10/cut-review-local-model-inventory/inventory.json)，本次未重新加载或运行模型。
- 名称所示身份：Qwen2.5-14B-Instruct，Q4_K_M；内部模型标识、量化元数据与聊天模板仍待静态核对，不把文件名当成发布者版本证明。
- 不自动改用7B、Ollama模型或外部服务，也不下载替代模型。

下一步仅准备模型身份、提示词、上下文、运行设置、仅本地推理措施和失败阈值，并形成待确认的冻结稿。完成这些与开跑前留档之前，不调用模型。现有转写修复入口不用于本任务，不改生产代码。
