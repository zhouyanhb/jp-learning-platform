# Homophone Dependency Mode and Evaluation

`--homophone-dependency-mode {off,audit,enforce}` (requires
`--enable-homophone-resolver`) controls the experimental dependency-parse check
that already exists in the resolver. The default is `off`, which is the previous
behaviour.

| Mode | Effect |
| --- | --- |
| `off` | No verifier. Inflected-form candidates are not generated, so a verb such as `開け` is skipped with `inflected_candidate_not_generated` even when the language model ranks the right homophone (`空け`) first. |
| `audit` | Attaches the verifier but does not generate inflected-form candidates. Only corrections the resolver already accepted get dependency evidence recorded; results never change. Targets skipped as `inflected_candidate_not_generated` (347 in the recorded run) never reach the verifier and get no evidence, so `audit` is **not** an independent shadow audit of them. |
| `enforce` | Also generates inflected-form candidates, requires dependency support before replacing text, leaves unsupported cases unchanged and tags the sentence `homophone_review_required`. |

`enforce` can change transcript text. Run it into a separate `--output-dir`
and compare against a normal run before trusting it. The mode and the installed
GiNZA version are part of the homophone stage fingerprint, so switching modes
invalidates the homophone stage and everything after it. The transcription and
alignment caches are reused only when the new run sees the same `.cache`
directory; a new `--output-dir` starts with an empty one, so copy the old
`<output-dir>/.cache` into it first if you want to skip transcription.

Known limit: the same-reading rule cannot help when Sudachi reads a kanji with
a different reading from the spoken one (`席が開く` is read `ひらく`, spoken
`あく`). That needs reading-variant handling and is not covered by this mode.

## Evaluating a run

`data/homophone_dependency_evaluation/n2_2024_12_inflected_cases.json` lists
labelled cases: `replace` cases the resolver should correct and `keep` cases it
must leave alone, including `開け` in `席を開けて` (replace) and
`問題用紙を開けて` (keep). Score a run's stage artifact with:

```
python -m jp_learning_platform.homophone_dependency_evaluation \
    output/<dir>/.work/<run>/<audio>/02_align.json \
    output/<dir>/.work/<run>/<audio>/04_homophone_resolution.json \
    data/homophone_dependency_evaluation/n2_2024_12_inflected_cases.json
```

The first artifact must be the actual input to the homophone stage (normally
`02_align.json`, or the repair stage artifact if a repair stage was enabled).
The evaluator locates each case in that input and checks that applying accepted
decisions reconstructs the corresponding output sentence.

Independent shadow audit is separate from dependency mode `audit`. It runs only
after all formal decisions, creates a separate analyzer/model instance, and never
alters the formal decisions. Enable it with `--homophone-shadow-audit-limit N`;
optionally repeat `--homophone-shadow-audit-segment POSITION` to restrict source
segments. `--homophone-shadow-audit-candidates` and
`--homophone-shadow-audit-model-calls` bound scored candidates and scoring calls.
`--homophone-shadow-audit-target-model-calls` separately limits scoring calls
per target; when omitted it is estimated as `1 + N*(1 + 2K)` (N candidates, K
neighbours, at most 4) and capped by the global limit. The estimate is an upper
bound, not a promised call count: fewer neighbours and early stops use fewer
calls. The report records the effective limit, whether it was derived or
explicit, and each target's actual calls. Reports include only selected targets and aggregate selection counts;
every generated candidate has an explicit scoring and dependency status.
Use `--homophone-shadow-audit-sentence`, `--homophone-shadow-audit-offset`,
and `--homophone-shadow-audit-surface` to select an exact input sentence and
target. Sentence and offset are zero-based; offsets count Unicode code points.
Sentence or offset selection requires exactly one segment. If selectors match
more targets than the configured limit, the pipeline records a selection error
and preserves the formal result; offline replay exits with an error.
Results and elapsed time appear in `data.independent_shadow_audit` in the
homophone stage artifact. The report summarizes reading filters and records
dictionary reading alternatives; it does not list every discarded candidate.
The candidate cap counts only candidates that would be scored. Candidates whose
reading is unconfirmed (`reading_review_required`) are kept in the report with
that status and do not use cap slots. Candidates are capped in generator order,
not ranked before the cap; a relevant candidate can be omitted and is reported as
`candidate_limit`.

Dependency categories (`dependency_status`) are display groups; the verifier's
`dependency_reason` is always kept: `supported`, `inconclusive` (scored, not
enough evidence), `structure_stopped` (no usable neighbour, anchor, role,
attachment or context changed), `analysis_unavailable` (parser could not run),
`score_unavailable` (a neighbour score was missing) and `not_checked` (not run,
for example budget exhausted, with `dependency_budget_reason`). One shared
mapping (`dependency_state`) is used by the audit and both evaluators. A failed
audit report has the same top-level fields as a completed one; quantities that
could not be determined are `null`, never 0. The model-call budget counts scoring calls, not model
loading or morphology work performed while generating candidates.

Replay a target from saved artifacts without running audio transcription:

```
python -m jp_learning_platform.homophone_shadow_replay \
    output/<dir>/.work/<run>/<audio>/02_align.json \
    output/<dir>/.work/<run>/<audio>/04_homophone_resolution.json \
    --output output/<dir>/shadow-replay.json --segment 218 --sentence 0 \
    --offset 56 --surface 開け --limit 1 --candidates 8 --model-calls 80
```

Both artifacts must come from the same run. Replay verifies every input/output
sentence against accepted decisions before auditing, records artifact hashes and
environment versions, and writes a new report without overwriting either input.
Use the actual immediately preceding stage artifact if alignment was not the
last stage before homophone resolution. Offsets and segment numbers can change
between transcription runs. Results use the model and environment installed at
replay time, which may differ from those used for the original transcription.

Pass `--shadow-report REPORT` after the evaluator's three arguments to use a
replay report with matching artifact hashes. Without it the evaluator uses the
embedded independent audit, if present. The formal reference count is separate
from shadow coverage: `passed_unexercised` is not a validator pass, and
`expected_not_scored` and `known_gap` remain visible. Keep cases specify their
contrasting candidate with `shadow_candidate`. Reference agreement among
fully scored `supported` / `inconclusive` cases is reported separately from
structure-stopped, unavailable and unexercised cases; an incomplete audit or
reference disagreement produces a non-zero exit status. A known gap annotation
is printed even if the target was not included in the shadow report.

A `keep` case passes when the surface was not replaced; a `replace` case passes
only when exactly the expected text was accepted. A case whose sentence is not
in the artifact fails with `sentence_not_found`. The exit code is non-zero if
any case fails. Add cases before changing thresholds: a high language-model
score ratio alone is not evidence (`作る→造る` scored 38x but is a possible
orthographic variant and differs from the reference).

## Reading a result

### Evaluating the candidate review table

The review table is evaluated independently from the nine sentence-level
cases. It joins each row to the shadow sample by segment, sentence, Unicode
offset, original surface, and candidate. Stage artifact hashes, original stage
input/output, and the recorded reference file and line are verified first:

```
python -m jp_learning_platform.homophone_dependency_evaluation review-table \
    data/homophone_dependency_evaluation/shadow_review_24.csv \
    output/jlpt-n2-shadow-exact/shadow-sample-24.json \
    --input-artifact output/<dir>/.work/<run>/<audio>/02_align.json \
    --homophone-artifact output/<dir>/.work/<run>/<audio>/04_homophone_resolution.json \
    --output output/<dir>/review-evaluation.json
```

The default labels are the assistant's reference comparisons, not human
annotations. Add `--label-column human_label` to evaluate only human labels;
blank labels remain unlabelled and never inherit assistant labels. Coverage,
dependency status, and reference-versus-evidence outcomes are separate.
Candidates not generated, unscored or unavailable cannot pass; inconclusive
evidence is an abstention, not a rejection. Different kanji and kana of the same
word are accepted as directed by the reference labels, while `作る` and `造る`
are distinct under the user's rule. A successful command means only that the
report was generated, not that an accuracy or acceptance test passed.

### Sentence-level result fields

* `stage` says where the official path stopped for the target: `replaced`,
  `kept_unchanged`, `no_scored_candidate`, `score_rejected`,
  `dependency_rejected`, `other_rejection` or `no_record`. It reports what the
  recorded decision or audit says. `no_scored_candidate` means the expected
  word never became an acceptable, scored candidate in the official decisions;
  the audit row may still list preliminary candidates, so it does not prove
  nothing was generated. Separating generation, reading filter, scoring and
  dependency check needs the shadow audit.
* `dependency_checked` / `dependency_reason` show whether the verifier ran for
  that target, independently of the outcome. A replacement can be accepted with
  `dependency_checked=False` (mode `off`), and in `audit` mode the check runs
  but cannot change the result. Never infer a dependency check from `replaced`.
* `audit_reason` is the reason in `candidate_generation_audits` for the same
  position, when there is one.

## How cases are located

A case is found by `sentence_contains`. If that text occurs in more than one
sentence, or twice in one sentence, the case fails as `ambiguous_location`
unless it carries `segment_position` (and optionally `sentence_index`). The
found offset is mapped back to the pre-correction sentence, allowing for the
length change of earlier accepted replacements, and matched to the decision's
`target_start` exactly; a decision for the same surface elsewhere in the
sentence is never used. Several decisions at one position fail as `ambiguous`.
The shipped cases pin `segment_position` for this transcript; if the
transcription changes, re-pin them (a mismatch shows up as `sentence_not_found`).

### 句内形态与多读音候选（独立影子审计）

流水线和离线重放以正式同音词阶段输出的句子作为影子评分上下文。选择器及审核表继续使用该阶段输入文本的原始坐标；报告同时记录 `source_sentence`、`start` / `end` 和 `scoring_sentence`、`scoring_start` / `scoring_end`。映射前会核对已接受的替换能否完整重建正式输出；替换覆盖目标时标记 `target_changed_by_formal_correction` 并跳过，不猜测位置。以前的影子报告使用阶段输入作为上下文，其分数与新报告可能不同，不应直接混算。没有提供正式输出的底层调用显式标为 `input_before_correction`。

独立影子审计使用原句重新分析目标和候选，要求目标及替换后的候选各自恰好覆盖目标区间，并比较句内词性和活用形式。审计报告的 `candidate_generation.contextual_evidence` 记录目标原形、读音来源和各过滤原因的计数；候选记录包含 `morphology_evidence` 和 `reading_evidence`。现有候选来源仍受模型词表和构造方式限制，过滤计数并不等于全部可能词汇。

Sudachi 词典中的同形多读音只表示词典可能性，不是对音频的识别。原词有多个词典读音，或候选只能通过另一读音匹配时，审计标记 `review_required` 和 `reading_review_required`，不对该候选评分或执行依存检查。当前没有在此步骤提取音频读音证据；句内分析和词典记录也不能单独证明候选应当替换原文。正式纠正路径不使用这套扩展候选；即使影子审计生成了候选，也不表示它正确或已经通过验证。

每次重放应使用同一次运行保存的阶段产物，并留意候选顺序、数量上限和模型调用预算。未评分和待复核的候选不能计为依存验证通过；历史影子报告不会自动更新，需要重新离线重放。

### 按审核表批量检查候选覆盖

批量重放读取审核 CSV 中的精确句子位置，按目标去重并在单个进程复用模型。默认选择前 10 个目标，仅检查候选覆盖：不做模型评分或依存检查，不修改正式产物。`--offset` 可以跳过前面的目标，`--limit` 限制目标数；也可以重复传入 `--target-id` 选择审核表中的指定 ID。`--candidates` 限制每目标的候选数量，超限候选仍记录但标记为未评分。

```bash
python3.12 -m jp_learning_platform.homophone_shadow_batch \
  data/homophone_dependency_evaluation/shadow_review_24_complete.csv \
  "<同一次运行的 02_align.json>" "<同一次运行的 04_homophone_resolution.json>" \
  --output "<新的批量影子报告.json>" --limit 10

python3.12 -m jp_learning_platform.homophone_review_evaluation \
  data/homophone_dependency_evaluation/shadow_review_24_complete.csv \
  "<新的批量影子报告.json>" \
  --input-artifact "<同一次运行的 02_align.json>" \
  --homophone-artifact "<同一次运行的 04_homophone_resolution.json>" \
  --output "<新的评估报告.json>"
```

批量报告记录审核表与阶段产物的摘要；评估器会验证这三份文件与报告一致。表中没有选择的目标标为 `target_not_audited`，已生成但未评分的候选标为 `coverage_only`，读音不确定的候选标为 `reading_review_required`；均不计为验证通过。目标选择或执行失败会保留对应错误并使批量命令返回非零退出码。输出文件不可覆盖。评估完成的退出码只表示报告已生成，不表示候选正确。

### 带预算的批量评分与全部目标

默认仍只检查覆盖。加 `--score` 才会评分并做依存检查，`--model-calls` 是整次运行共用的全局评分预算，`--target-model-calls` 是每目标预算（省略时按 `1+N*(1+2K)` 估算并受全局预算限制）。全局预算用尽后，尚未开始的目标记为 `not_run`（`budget_reason: global_budget_exhausted`），评估器记为 `target_not_run`，不是被拒绝；报告状态区分 `global_budget_exhausted`（全局预算用尽）和 `target_budget_exhausted`（只有单目标预算用尽）；两种原因分别由 `global_budget_limited_targets` 和 `target_budget_limited_targets` 统计，`not_run_targets` 是因全局预算未开始的目标数量，实际调用数在 `model_calls`。

每个目标的 `budget_reasons` 汇总全局和单目标预算原因；正常完成或没有触及预算限制时为空列表。因全局预算未开始的目标包含 `global_budget_exhausted`；目标执行发生异常、无法确定完整原因时为 `null`，不视为没有受限。

`--all-targets` 默认从阶段产物取「正式流程未生成屈折候选」的目标，审核表可以省略（只传 `INPUT_ARTIFACT HOMOPHONE_ARTIFACT`），目标 ID 形如 `all-段-句-偏移`。加 `--include-rejected-decisions` 还会纳入已产生正式决策但未被正式接受的屈折动词和形容词，按原句内形态和精确位置判断；旧目标保持在前，新目标追加，`target_selection` 记录去重、形态不匹配等统计。这是可选扩展，不代表覆盖了所有潜在转写错误。用 `--offset` 和 `--limit` 分段，例如先 `--limit 10` 实测耗时再决定批大小；默认 `--limit` 仍是 10，要覆盖全部目标需要显式调大。

单目标重放也接受 `--include-rejected-decisions`；流水线中可用 `--homophone-shadow-audit-include-rejected-decisions`，并必须启用影子审计。报告保留候选生成目标来源和精确位置对应的正式决策及原因；影子评分不更改正式文本。目标被正式接受的其他纠正覆盖时依然跳过。重新生成候选的形态证据不能作为自动替换或语义正确的证明。

`--include-compound-nouns` 可选地追加原始审计中词典无候选或被预筛选截断的名词目标；单目标重放支持同名开关，流水线对应 `--homophone-shadow-audit-include-compound-nouns`。目前只处理词典可支持“动词／形容词连用形＋名词性接尾辞”拆分的情况；这种拆分只是候选假设，并不证明真实语义构词。候选范围受模型词表和该拆分方式限制。替换后的一个或多个形态素必须连续、完整地覆盖原目标区间，组成词、词形和句内读音均须校验。所有此类候选均保留 `review_required`，不开未确认读音评分开关时不会评分；评分也不能证明音频读音或授权自动替换。现有依存验证器无法可靠对齐拆成不同数量词元的复合词，因此此类候选标记 `dependency_status: not_checked`、`dependency_reason: compound_dependency_alignment_unavailable`，不将分词变化误称为结构拒绝。原审计原因保存在 `source_audit_reasons`。

审计会记录各拆分假设、完整词的词典证据以及句内词元边界。当前生成器还要求唯一拆分假设和可从词典原形重建的书面词干；不满足时标记 `compound_decomposition_needs_review`，不生成候选，评估覆盖记为 `decomposition_needs_review`，批量报告单独统计 `decomposition_review_targets`。这是生成能力的保守限制，不表示假名词干或多个假设一定不能构成复合词。完整词典条目、句内词元和读音也不能证明语义构词；候选仍须人工复核。

`--score-unconfirmed-readings`（需同时 `--score`，默认关闭，仅影子批量可用，不进入正式流水线）允许给读音未确认的候选评分。此时它们像普通候选一样占用评分限额，超限仍标 `candidate_limit`；记录保留 `review_required`、`automatic_replacement_allowed: false` 和 `score_scope: shadow_only_unconfirmed_reading`。语言模型分数和依存结果不能确认词典读音，评估器把它们的结果单独计为 `unconfirmed_reading_*`，不并入普通候选的支持统计。

全局预算在调用发生时从整次运行共用的计数器扣减，评分中途异常之前已发生的调用仍然计入，失败目标的 `model_calls` 是实际调用数而不是 0。`unconfirmed_reading_selected` 是准备评分的数量，`unconfirmed_reading_scored` 是实际得到分数的数量。

评估器报告的 `unlabelled_shadow_candidates` 按当前所选标签列判断：有审核行但该列为空的候选记为 `row_without_label`，标签为「待确认」的记为 `pending_review`，没有审核行的记为 `no_review_row`，分别按依存状态计数，并列出需要人工审核的 `supported` 候选；这些候选既不算正例也不算反例，也不进入 `outcomes`。总体和按标签的 `dependency_status_by_reading` 按读音证据分三组：`review_required`（明确待复核）、`context_match_no_audio`（句内读音一致，但没有音频确认）和 `unknown`（未生成、未运行，或旧报告没有读音证据）。当前没有任何候选经过音频确认，所以不存在“已确认”一组。每行的 `reading_state` 给出所属分组。

### 从参考稿生成待审核差异

`homophone_reference_diff` 不做模型评分，将转写句子对齐到参考稿，并列出可能同音的写法差异和正式阶段记录。它会漏掉未对齐或未识别的差异，不能据此计算错误总数或召回率。

```bash
python3.12 -m jp_learning_platform.homophone_reference_diff \
  "<02_align.json>" "<04_homophone_resolution.json>" "input/source-text1/<参考稿>.md" \
  --output-csv "<新的 reference_diff.csv>" --output-summary "<新的 reference_diff.json>"
```

CSV 的 `start_char` 是输入句子里的偏移，`candidate` 是参考稿写法；`human_label` 和 `review_note` 留空。`category` 为 `same_reading` 或 `dictionary_alternative_reading`；读音不同的差异只计数。`orthography` 按实际不同片段区分汉字、假名与混合或数字，并不判断对错。正式修正仅在目标范围可重建时比较，无法确定时为 `formal_ambiguous`；`formal_audit_only` 只表示有重叠审计记录，不证明候选已生成。

行上附有 `alignment_coverage`、`alignment_lines` 和 `alignment_method`；原文对齐失败时，仅对读音完全匹配且整份参考稿中唯一的行使用 `unique_full_reading` 回退。同音句依然可能错配，全部候选都须核对上下文。对齐不上或存在多个相同读音候选的句子列入摘要 `unaligned_sentences`。提高 `--threshold` 不能保证对齐正确。摘要记录输入和参考稿哈希，便于确认来源。

`skipped_differences` 列出没有配对的纯插入、纯删除和超过 8 个字的替换，以及对齐后没有公共片段的句子。行首的说话人标记（`男１：`、`女：`）只在比较时被屏蔽，不会当作多出的文字；报告里的原文片段始终从未屏蔽的参考稿按坐标截取，所以跨行时可以包含标记。每条带 `located`：为真时有 `source_start/end`（输出句子偏移）、`reference_start_line` 与 `reference_start`（起始行及行内偏移）、`reference_end_line` 与 `reference_end`（结束行及该行内的偏移），以及去掉空白和标点的 `source`/`reference` 和原文 `source_original`/`reference_original`；为假（`no_common_block`）时无法定位具体差异，只有整句和整个对齐窗口的原文以及起止行号，没有偏移。`needs_alignment_review` 只是提示：为真表示片段较长、不是表面对齐或无法定位，更可能是对齐错位；为假不表示差异可信。参考稿与录音本身不一致（例如参考稿没有收录的「うん」「そう」）也会列为插入，该字段可能是假，它们不是已确认的漏识别。参考稿一侧只取与句子对应的部分，所以句子末尾之后的参考稿多出文字不会出现在这里；这些计数不是漏字总数，也不能当召回率。

