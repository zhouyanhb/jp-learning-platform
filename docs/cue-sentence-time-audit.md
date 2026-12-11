# 字幕和学习词时间审计

若需要标识经过人工确认的字幕时间，可同时传入
`--reviewed-timing-artifact <09a_reviewed_subtitle_timing.json>` 和
`--reviewed-audio <实际处理的音频>`。工具会核对成功状态、运行 ID、音频
SHA-256 和全部最终字幕身份，再在相关行的 `reviewed_timing_cue_indexes`
中标出；原来的时间差异常及数量仍保留。缺少来源哈希、来源不同或字幕不匹配时
明确报错，不能把未核实项目标成已审核。旧阶段产物不含音频哈希，不能用于该标记。

这个只读工具检查最终 listening JSON 中，字幕时间是否覆盖其来源学习词的对齐时间。它不读取音频，不判断真实发音是否完整，也不修改输入、缓存或字幕流水线。

```bash
python -m jp_learning_platform.cue_sentence_time_audit \
  path/to/listening.json \
  --output-csv path/to/new-rows.csv \
  --output-summary path/to/new-summary.json
```

输出文件必须是不同的新路径。默认时间容差为 0.05 秒，可通过 `--tolerance` 调整为有限的非负数；0 表示严格比较。`--long-gap-seconds` 默认为 2 秒，可调整为有限正数。词时长或词间时间达到这个值仅是待复核的时间异常，不代表检测到了音频静音。

输入需要有 `segments`、`subtitles` 和每句唯一的文档级 `index`。检查学习词时使用句内原始 Unicode 码点坐标 `source_start_char` / `source_end_char`，字幕使用半开来源区间 `start_char` / `end_char`；各词、字幕文本必须和对应原文片段相符，字幕允许现有的显示标点及空白差异。范围缺失、无效、找不到或歧义、词和原文不符、时间无效、时间为估算或估算状态未知的词均计入对应的 `learning_words_not_checked_*`，不计入 `learning_words_checked`。缺少学习词的句子单独计数。

完整落在一条字幕中的词，检查其对齐开始和结束时间均在该字幕范围内。跨字幕词检查首条字幕包含词的起始时间、末条字幕包含词的结束时间，并验证字符范围连续、无歧义；相关字幕的时间间隔另以 `cue_gap` 报告。这不能确定跨字幕词内部每个字符的真实发音时间。`learning_words_checked_full` 和 `learning_words_checked_partial` 分别统计已检查的完整词和跨字幕词；`learning_words_checked_with_issues` 和 `learning_words_checked_without_issues` 是对齐时间检查结果，不是听音通过或失败。

字幕未指向句子、指向不存在的句子、范围缺失或无效、文字不符合来源、时间无效等会单独计数；句子没有字幕时，其词会计为未映射。缺少句子索引或索引重复会报错。CSV 对存在异常或无法检查的词给出句子和具体原因，摘要保留各类数量及容差。报告不提供可审计词的独立音频核验，也不会发现所有对齐错误：例如超长词小于筛选阈值、整词时间本身偏移，或对齐时间连续但真实声音跨越字幕边界时，都可能没有覆盖异常。

已审核阶段决定支持仅`reviewed_start_seconds`（提前字幕开始）、仅`reviewed_end_seconds`（缩短结束）或两者；未提供的边保持原样。审核标记核对实际生效的两端。字幕因人工提前开始而早于句子模型时间时，`cue_starts_before_sentence`仍保留，仅附审核身份标记，不把原始模型时间改写成真值。旧的仅结束时间决定仍兼容。
