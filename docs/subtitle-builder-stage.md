# Subtitle Builder Stage

The subtitle builder stage is the workflow boundary for turning repaired
transcript segments into subtitle entries.

## Stage Contract

`SubtitleBuilderStage` accepts a configured `SubtitleBuilder`. The builder is a
protocol implemented by infrastructure, plugin, or application adapters and
receives a `SubtitleBuildRequest` containing:

- the source audio path from the current document
- the pipeline working directory
- the pipeline run identifier
- the repaired document segments

The builder returns a `SubtitleBuild`.

## Source Ranges

Every subtitle built from a sentence records where it came from:
`source_sentence_index` plus a half-open character range `start_char` /
`end_char` into that sentence's text. When a long sentence is split into half
sentences, the ranges tile the sentence exactly. The domain validator enforces
this concatenation invariant; see `docs/listening-json-schema.md`.

## Build Output

`SubtitleBuild` contains the source path and built domain `Subtitle` objects.
on subtitles when upstream alignment data provides them.
The stage validates that:

- the document already has repaired segments to build from
- the builder returns `SubtitleBuild`
- the returned source path matches the request source path
- at least one subtitle is produced

After validation, the stage writes the built subtitles into a new immutable
`Document` on the next `PipelineContext`. Existing segments are preserved so
later stages can merge, optimize, validate, and write subtitles with access to
the repaired transcript context.

## Duration and playback coverage

`max_duration_seconds` is a planning target, not permission to cut audio off
while retaining the text. A sentence longer than the target is considered for
safe, supported internal cuts; an indivisible word or sentence with no suitable
cut keeps its full aligned range even when that range exceeds the target. The
selected split points and source character ranges still cover the source text.

The existing audio-supported short-response tail repair remains separate and
may shorten a response when it finds a qualifying quiet interval. Preserving
an alignment time does not prove that the real speech is complete or excludes
neighbouring speech. Alignment errors and overlapping word times can cause a
midpoint cut to miss an aligned word even after the hard cap is removed. Run
the optional `cue_sentence_time_audit` for aligned coverage and long-word
candidates; it does not run automatically or verify the audio. See
`docs/cue-sentence-time-audit.md`.

## Boundary

The workflow stage does not decide subtitle splitting rules, readability rules,
or output formatting. Those responsibilities belong to the configured
`SubtitleBuilder` and later dedicated pipeline stages.
# ASR 边界作为辅助证据

词级 ASR 段边界仅在词文本与句子原文能精确对应、边界不落在学习词内部、且依存分析单独支持该切点时，为常规规划增加很小的择优分数。它不证明换人，不覆盖整句保护或完整从句规划，也不强制后续合并器保留该切点。原文无法可靠映射或缺少句法证据时不使用。这个信号不校准播放时间。


## Case-marked adverbial nominal frames

The planner excludes cuts inside a modifier attached to a case-marked adverbial
nominal head when Sudachi morphology and the full dependency graph agree.
The protected range includes the modifier's required left arguments, so moving
a bad verb/head cut backward cannot strand its case-marked object. This is
structural evidence, not a surface list of temporal nouns or an ASR-boundary
command. Missing/inconsistent evidence, internal punctuation and independent
discourse are not used to expand the protected span. Other legal cuts remain
available; sentence/word payloads and the long sentence's outer time range
are preserved in the recorded development regression.

The July-2010 replay changes only the recorded display cut, moving it between
enumerated items instead of between 行く and 前に. It does not establish that
the new acoustic cut is precise or that all display plans are optimal.
See tests/test_recorded_temporal_display_frame.py and
tests/test_temporal_modifier_spans.py. No Dec-2010 descriptive observations
are used to design this rule.

### 完整主句的长度余量（2026-11-08）

依存支持的从句结束后，直至句末的主句也可使用既有的四分之一字数余量，仍受10秒时长限制。切点可包含紧随从句标记的标点。这避免仅因主句略超42字而改切到其列举、修饰或宾语内部；不是遇到「けど」就必须切。2010-07开发样本现于「行ったんだけど、」后切，后续43字保持一条；先前仅保护「行く前に」的验收不充分。

### 引用内容与表达谓语（2026-11-08）

依存结构中，advcl带PART引用标记且连接后续VERB、又无列举case标记时，不把引用内容末尾奖励为完整从句。它仍参与一般切点评分，并非禁止所有长引用分段。2010-07开发句现于「思ってるんだけど、」后切；没有新增固定词表或音频时间规则。

### 只读候选探针与短片段惩罚消融

第三版工具已合入：`experiments/probe_display_boundaries.py`记录真实构建器的内部调用，区分安全点、进入规划的候选、原始优先级、规划优先级和实际切法。词间gap来自对齐，不是实测停顿；依存词元标为额外解析。它使用当前代码及默认配置，不还原历史运行，也不读音频。

```bash
python3.12 experiments/probe_display_boundaries.py \
  "<字幕构建前、缓存格式的阶段产物.json>" \
  --contains 'そうですね' --tokens --json "<新的探针结果.json>"
```

`experiments/replay_short_piece_ablation.py`在记录的真实规划参数上重跑生产规划器，再在独立命名空间中仅将源码内唯一的`max(0, 10 - chars) * 2`替换为0。找不到唯一替换点时停止；原规划重跑不一致时记录位置和原因、不解读。报告保存规划器源码摘要及编辑内容。没有复制代价估算，不修改生产函数、权重或字幕文件。

```bash
python3.12 experiments/replay_short_piece_ablation.py \
  "<开发样本构建前产物1.json>" "<开发样本构建前产物2.json>" \
  --json "<新的消融结果.json>"
```

JSON输出不能覆盖任一输入（含路径别名）。这些工具临时替换模块内部函数，只供独立的单线程诊断进程使用，不在运行中的服务或并行流水线内调用。输出描述当前构建器的局部选择，不包含下游合并/优化验收，不判断新切法更好，也不保证播放边界准确。使用已暴露开发材料，不使用冻结的2010-12调规则；三句验证用例不构成泛化评估。

### 缓存依赖覆盖（2026-11-08）

`WordSubtitleBuilder.cache_fingerprint_identity`现在显式声明当前输出调用链上的18个模块级函数：时间边界/来源偏移、完整结构保护、切点评分、路径规划、短应答显示和短字幕补长。按名称在计算指纹时取得实际函数并哈希源码；未被调用的`_furthest_display_boundary`、`_raw_offsets`不纳入。运行器已有的整个类源码哈希继续覆盖`build`、`_display_cues`及其他类方法，不需要为这次缓存声明改动调整显示规则revision。

同时声明默认Sudachi包装类（独立接续词扫描在自定义分析器下仍使用它）、依存评分函数、默认GiNZA包装类及模型加载函数（含显式传入默认类实例），以及短应答检测/音频解码/安静尾部判断三个实际被调用函数。指纹计算只读源码与已安装版本，不构造分析器、不加载模型、不解码音频。

构建器专属函数改动使构建阶段及后续缓存失效，ASR/对齐/学习词前缀仍可复用；下一次使用普通缓存运行即可，无需`--no-cache`。共享依赖如安静尾部检测也被更早的句尾修复器使用，改动时那个真实消费者也应重算，不能一概承诺所有辅助函数变化只影响构建之后。

验证：246项相关测试通过；真实磁盘缓存测试在仅替换补长函数后，ASR/对齐/学习词调用次数保持1，构建/合并/优化/校验增至2，实际SRT反映测试改动，再次运行命中新缓存。另有当前本地调用图覆盖检查、逐函数源码变化、解析/检测依赖、无效旧函数不失效和无推理副作用检查。输出逻辑AST（排除指纹声明/计算）与修改前归档相同，最新交付文件摘要不变。证据见output/subtitle-builder-cache-dependency-fix-2026-11-08/verification.json。

范围仅限已核实的构建器依赖，不宣称完整追踪任意自定义分析器的可变状态、用户词典内容、模型权重或ffmpeg等原生工具版本；这些既有环境限制没有在本次扩展。


## Copular discourse restart regression

At a supplied phrase onset, a copula plus connective may introduce the next
clause after either a finite predicate or a predicate ending in a conjunctive
particle. Morphological copula classes distinguish this evidence from a tense
auxiliary completing the preceding predicate. No recording-specific text or
boundary offset is used, and this is display evidence, not speaker-turn inference.
See [regression reconciliation](display-regression-reconciliation-2026-11-09.md)
for accepted text-only alternatives, original assertions retained, known prefix
parse limitations, and the development-only impact check.
