# 跨说话人合并审计

`cross_speaker_merge_audit` 用带说话人标记的参考稿（`男１：`、`女：`）检查输出里哪些字幕或句子把两个不同说话人的话合在了一起。它只读、不用模型，用来先量出问题在哪个阶段出现，再决定修哪一层。

```bash
python3.12 -m jp_learning_platform.cross_speaker_merge_audit \
  "<output/xxx.json 或 04 之前的阶段产物>" "input/source-text1/<参考稿>.md" \
  --output-csv "<新的 merges.csv>" --output-summary "<新的 merges.json>"
```

- 输入可以是最终输出（`subtitles`）或阶段产物。阶段产物有字幕时检查字幕，否则检查句子。用阶段产物作输入时，可重复传入 `--compare-artifact <同次运行的阶段产物>`，摘要中的 `stage_trace` 列出时间重叠的片段，辅助核对原始转写、断句和字幕。它不证明片段的精确来源，也不自动判断合并发生在哪一步；不同运行或音频的产物会被拒绝。最终 JSON 缺少运行身份，不能作为阶段对照的主输入。
- 类别：`different_labelled_speakers`（两行说话人不同）、`labelled_vs_unlabelled`（带标记的话与无标记的题干合并）和 `alignment_uncertain_repeated_text`。同一说话人的连续行不报。
- `exclusive_chars` 统计完整匹配块在其他单条参考行均未出现的字数，并非逐字唯一性证明。证据不足标为 `alignment_uncertain_repeated_text`；选中单行但完整文本也出现在不同说话人的另一行时同样标为存疑。`repeated_text_lines` 列出证据不足的已选行或单行匹配时的备选行号；`matched_spans` 是去空白和标点、Unicode 规范化后的输出单元偏移，不是参考稿偏移。这些检查不会发现所有近似重复或拆散的重复。
- 每行带 `reference_lines`、`speakers`、`matched_chars`（各行被覆盖的字数）和时间，`human_label`、`review_note` 留空。
- 行首及句号、问号、感叹号或空白之后的行内标签会拆成参考发言单元，`reference_ranges` 记录原始行内半开字符区间；题干和未标注续行保持未知，不自动继承前一行的说话人。引号内的标签样文字不作为换人，并在摘要的 `ambiguous_reference_labels` 中列出；如果该标签所在的引号到行末仍未闭合，`reason` 为 `unclosed_quotation`，否则为 `inside_quotation`。不闭合的引号会遮住之后的标签，请核对原稿；引号状态按行重置，不支持跨行配对。行内未标记的题干可能仍落在前一个发言单元中，所有标签均须结合上下文审核。
- `--output-split-csv <新文件.csv>` 另行抽取相邻字幕在同一条有标记参考句内精确匹配的切点，记录原稿行、起止位置和边界两侧位置。这些是句内切点候选，不是过度切分判断：从句边界、时长和可读性都需人工检查；未精确匹配或多处匹配的片段不会被判为正常。参考标点可能不对应实际语音，句内题干也可能被误关联到前一个标签。
- 一个参考稿行可能包含多个说话轮次，对齐也可能出错，未对齐的单元只列入摘要的 `unaligned`，不会被当作没问题。所以结果是待审核候选，不是错误总数，也不能当召回率。
- `--min-chars` 控制一行至少要被覆盖多少个字才算“包含该行”（默认 4）。说话人标记格式可用 `--speaker-pattern` 调整。
