# Round 32A：非共享边界发音补全的独立生产准入验证

日期：2026-12-18  
阶段：冻结策略、静态测试、开发集回放已完成；独立录音真实推理尚未执行。  
原则：用户只上传音视频，不提供特例、人工时间表或参考文本。仅使用已有正式字幕及其源文字/时间，自动动作仍 ABSTAIN。

## 1. 为什么只推进非共享延长

Round 31C 已绑定真实排序证据、盲听映射及人工标注：24 条原窗口阻塞且已生成候选的开发样本；23 次排序；15 条推荐完成听音。6 条当前句从有边界问题变为完整，其中 045 删除音频归属矛盾；009 主要改善邻句但归属不确定；049 仍有缺陷且相邻句标注发生变化，不能认定安全。049 的邻句首部实际没有改变，不能断言标注变化由调整引起。

冻结一个事后发现的通用子策略：既有排序器真正选择的非共享首部/尾部延长，保留另一侧和邻句范围、无新增重叠，不选替代候选、不新增声学阈值。旧开发集回放 10 条中 4 条补全、6 条原本完整且仍完整；0 条观察到新增缺陷。该结果存在事后选择偏差，不能认定已经达到生产安全性。10 条零退化的独立二项近似 95% 单侧上界仍约 25.9%。

## 2. 独立样本预先固定

使用已有正式 JSON 和对应录音（用户的 32 份 N2 输出目录）：

| 录音 | 样本 |
|---|---:|
| 2017 年 12 月 N2 | 20 |
| 2018 年 12 月 N2 | 20 |
| 2020 年 12 月 N2 | 20 |
| 合计 | 60 |

这些录音未参与 Round31A/B/C 的开发（2023/2024/2025 七月），也不同于已知 R30E/G 的 2022/2021 七月以及 R30C 的 2019 七月。无法证明此前整个 R1–R30 所有实验均未听过这些年份；因此称为本策略独立留出，不宣称历史全部未知。如其中一份已用于该延长策略开发，或输入文件缺失，停止并报告，不自行换录音。固定录音名只用于离线实验选样，不用于产品规则。

对每份录音：
1. 核对正式 JSON 的 source_path 与 MP3 绑定、源文件不同 SHA、Unicode 字符范围、全体字幕采样范围、现有代码和冻结模块哈希。正式 JSON/SRT、源音频、实验辅助文件在前后校验。
2. 现有 FFmpegAudioNormalizer 每份调用一次，在新报告目录创建 16kHz 单声道 PCM16 WAV（不会走生产缓存）。记录文件 SHA、真实帧数。无需 Whisper ASR、WhisperX 全量对齐、MFA、VAD。
3. 直接调用冻结的 LocalWindowBuilder，复现原 Observer 的 500ms 扩展、3000ms 上限和旧源句/原字幕外包区间。仅 exact “Original target hull exceeds maximum allowed window” 阻塞进入抽样总体；无源范围、其他 blocker 单独计数。不是简单以字幕时长猜测原阻塞。
4. 两侧仍用 Round31B 的 500ms 上下文和 12 秒推理预算。对所有原 hull-blocked 样本先以固定 seed（脚本中写明）对 SHA256(seed|录音|字幕 index) 排序，前 20 条不放回。包含 cap、映射失败、后续 Anchor 失败；不替换。所有 60 条的样本计划、输入 SHA 在模型加载前写入 round32a_frozen_plan.json。
5. 一次真实 CTC 模型加载，每录音一次 PCM reader，最多 60 组生成和 60 组排序，每组最多 5 个候选（含原字幕）。这比全量 Pipeline 便宜，但真实 CTC 多候选可能耗时，运行中查看逐条输出；不得把预测耗时当实测。

## 3. 冻结决策过程（不先筛候选）

调用原版 Round31B evidence()、Round31C plan_row()/score_once()。完整保留四个方向、单方向最近的可行端点、Anchor 支持、共享边界几何检查和原字幕同组的比较，再用原 V2-A 真实排序。必须是原排序器选出的非原字幕、原与新真实 CTC 与边界特征齐全，且为 HEAD_EXTEND/TAIL_EXTEND、非共享边界、只增加一侧音频。其他一律 abstain，绝不重新从候选中选另一个延长项。不得强制 TARGET_MATCH（先前已观察到 UNKNOWN 的真实改善）。

新增批量几何保护：若两个不同字幕的完整新范围发生重叠，双方一起否决，不按 ID 或顺序选择一个。当前仅能在本轮冻结样本的入选候选间验证；正式生产全量应用还须对所有待改范围同时验证。独立播放的邻句原 PCM 和时间区间在单个比较内保持不变。

## 4. 冻结人工验收标准（不看实际留出结果调整）

全部最终入选方案盲听 A/B；对变化片段标注发音归属。无候选/非延长/其他排序结果只计入覆盖率分母，不作为安全成功。当前句要看整句首尾，听错或无法确定明确标注。若 transcript 本身有非边界问题，不把听感误标为完整。原邻句按需听，时间和音频字节不因本次单句对比改变。单标注者，不能估计标注一致性。

- 至少 20 对完整人工审核、至少 5 条确认改善（至少分布在 2 份录音）。
- 确认改善：原句同侧明确截断，新句完整无串音，新增片段归属当前句发音。
- 保持完整：原与新均完整无串音；若变化片段标注上一句/下一句/混合发音，保守列为安全不确定。片段归属无法判断但 A/B 均明确完整，不自动算新增缺陷，单独报告未知归属数量。
- 观察到的新增退化必须为 0。原完整变截断/串音，或原缺陷变成另一明确缺陷，一律阻断。
- 安全未解决必须为 0：新句非完整、无法判断、原非边界问题、改善方向不一致、原有缺陷无法证明消除、归属冲突等。不会把“不确定”算作安全。
- 最少审核数不足则停止，不继续扩大样本或更换录音。准备好的音频仍可保留；无需在最低样本数不足时立即增加听音工作。
- 只允许一次固定实验，不因结果不理想调阈值、改策略、替换样本。结果不满足即冻结该方案的自动准入，在保留现有只读或用户确认机制的情况下结束这条策略的生产自动化尝试。
- 通过只表示可提交限量、默认关闭、可回滚的生产试运行方案供用户决定；不代表所有录音零退化。20 对零退化时，独立二项假设下 95% 单侧风险上界约 13.9%；同录音相关性使这一估计可能过于乐观。不能宣称绝对无新增缺陷，不能直接默认启用自动修复。沿用用户“不能引入新问题”要求，未授权自动修改正式字幕。

上述数量是本轮建议预注册的工程/研究预算及观察条件，不是声学阈值，也不是依据实际 R32A 结果拟合。

## 5. 文件与命令

项目目录：
- experiments/round32a/round32a_extension_holdout.py
- experiments/round32a/test_round32a_extension_holdout.py（也支持 tests/）
- experiments/round32a/ROUND32A_PROTOCOL.md
- experiments/round32a/round32a_development_replay.json

继续使用上次实际验收版本：
- ~/Downloads/round31a_defect_audit.py
- ~/Downloads/round31b_window_coverage.py
- experiments/round31c/round31c_one_sided_comparison.py

若路径变动只改命令参数，不改 SHA 校验。

```bash
.venv/bin/python -m pytest experiments/round32a/test_round32a_extension_holdout.py -v
.venv/bin/python experiments/round32a/round32a_extension_holdout.py \
  --helper-dir ~/Downloads \
  --round31c-dir experiments/round31c \
  --measure
```

不带 --measure 仅检查输入文件和代码，不做归一化、抽样、推理；带 --measure 一次完成（记录模型加载前的冻结计划）。只写 reports/round32a_extension_holdout/run-*/，若失败查看 progress.json 与终端错误，不补造完整证据。

执行完先看终端 pairs 数量。若不足 20，不必立即听音，先回传 frozen_plan 与 evidence；否则按打印的路径打开 review.html，不提前读 review_key.json，完成全部盲听并导出 round32a_blind_review_results.json。

可在本机直接执行完整音频身份核验与摘要（将 RUN 替换为实际打印目录，下载文件路径按实际修改）：

```bash
.venv/bin/python experiments/round32a/round32a_extension_holdout.py \
  --summarize reports/round32a_extension_holdout/run-实际目录 \
  --review ~/Downloads/round32a_blind_review_results.json
```

该步骤无需推理；验证实验统一 plan/evidence/key/review 文件、所有试听 WAV 与源 PCM 的实际逐字节身份、所有盲听映射与保护文件。回传 round32a_frozen_plan.json、round32a_evidence.json、review_key.json、盲听导出和 round32a_acceptance.json（若执行 summarize）。

## 6. 已完成与尚未完成

11 个标准库 unittest 通过，覆盖固定样本、失败不补抽、双向延长/禁止共享或双侧调整、批量冲突、同侧改善与新增缺陷判断、调用真实冻结窗口构造器的接口契约（测试替身），以及合成 WAV 的完整 evidence→key→review→验收身份核对和篡改拒绝。R31C 实际报告、review key 和人工标注上静态回放复现 4 改善 / 6 保持完整。详见 round32a_development_replay.json。云端无法访问三份独立录音/正式 JSON 或真实模型，所以尚未验证其实际输入是否齐备、实际覆盖率、CTC、排序、盲听和生产安全；不能虚报独立结果。
