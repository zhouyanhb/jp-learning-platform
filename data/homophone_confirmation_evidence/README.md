# 同音／近音诊断的人工确认层

这是诊断证据目录，不是生产修正目录，不调用转写、模型或音频检测，不修改正文或时间。

`catalog.json` 的每条记录包含：固定输入产物 SHA-256、段号、句索引、原文字符范围、完整原句、原片段、确认文案、确认范围，以及可追溯的来源和原话。运行通用挂接逻辑时，只有输入摘要、唯一源位置、完整原句和字符范围都相符才挂接；仅录音日期相同、仅时间相近、仅范围重叠都不算。

- `wording`：确认要采用的文案，不额外声称独立听音已核实。
- `heard_word`：已有听音确认的词，不确认精确时间边界。
- `reading_only`、`timing`：不自动转成文字正确性标签。
- 多条确认相互矛盾：报告冲突，不自动挑一条。
- 来源可核对但机械清单没有该行：保留未挂接状态，不强行扩展近音分组。

当前只明确接入两份可追溯证据：2025-12「お金→おかげ」文案确认与「前年」听音确认。不是说其他录音没有人工确认，只是尚未接入；参考稿本身不能进入本层。

与生产 `data/reviewed_transcript_corrections/catalog.json` 的用途不同：本目录不应用替换。绑定到现存02输入的摘要证明的是该份文本定位，不证明先前听音对应的历史音频字节与当前文件完全一致；每条 evidence 中保留限制。

复用已有工具的可选参数 `--confirmations data/homophone_confirmation_evidence/catalog.json`；没有该参数时不新增确认。CSV 的 `confirmation` 为 JSON 列，与 `human_label`、`accepted`、`applied` 分开，不代替它们。

确认层函数支持显式 `candidate_role=policy_selected`，用于所选决定的证据挂接；此时标签为 `supports_policy_selected_candidate`。默认参考差异用途不变，不改生产应用行为。
