# Round 13: Overlap Text Cleaner Baseline & Counterfactual Experiment

## 实验概述

本轮实验对`AuditableOverlapTextCleaner`生产函数进行基线验证和反事实实验，使用两个固定样本：
- **Sample 026**: 2016年07月N2听力_nov13_27b37ae6_200_201
- **Sample 030**: 2015年12月N2听力_nov13_f1538b61_331_332

### 纠正历史错误

1. ✅ Sample 026是**2016年07月**N2听力，不是2012年07月
2. ✅ 04a单字符特殊策略要求Unicode category == "Lo"，ASCII数字属于"Nd"类别，会在形态分析前被拒绝
3. ✅ 降低`min_duplicate_characters`不能保证修复两个样本
4. ✅ 当前04a删除右侧重复Word后，不会自动恢复左侧Word的完整发音范围
5. ✅ 当前源码与历史运行版本可能不同

## 样本验证

从冻结的`samples_manifest.json`按完整stable_id查找唯一记录，验证：
- ✅ 录音名称匹配
- ✅ 左右position匹配（200/201和331/332）
- ✅ 文本匹配
- ✅ 历史时间范围匹配

## 实验配置

### 生产环境配置确认

通过查看`src/jp_learning_platform/__main__.py:428-430`确认：
```python
overlap_text_cleaner=AuditableOverlapTextCleaner(
    morphological_analyzer=morphological_analyzer
)
```

`AuditableOverlapTextCleaner`默认配置（`src/jp_learning_platform/infrastructure/overlap_text_cleaner.py:24-28`）：
- `min_duplicate_characters`: 2
- `max_contiguous_gap_seconds`: 0.1
- `max_single_character_gap_seconds`: 0.25
- `anomalous_seconds_per_character`: 1.5

### 真实输入来源

使用前一Stage `04_homophone_resolution.json`作为04a的真实输入，通过`pipeline_cache.py`中的`_context_from_payload`函数反序列化恢复真实Segment、Sentence和Word对象。

## 实验结果

### 实验A：基线（生产配置）

#### Sample 026 (2016年07月N2听力)

**输入：**
- Left (position 200): text="2", time=[1768.626, 1768.647]
- Right (position 201): text="2 用事が終わったらまた来れば", time=[1768.71, 1771.4]

**条件分析：**
- `min_duplicate_characters=2`，prefix长度必须≥2
- Left text="2"，Right首word="2"
- **candidates: []** （空，因为prefix长度1 < min_duplicate_characters=2）
- 单字符特殊策略检查：
  - repeated_char="2"
  - unicode_category="Nd" ❌（不是"Lo"）
  - gap_seconds=0.063，在范围内

**结果：**
- `prefix_count: 0`
- `reason: ""`
- `decisions_count: 0`
- **未发生任何清理**

#### Sample 030 (2015年12月N2听力)

**输入：**
- Left (position 331): text="1", time=[1909.229, 1909.251]
- Right (position 332): text="1 ヨーグルトの味の評判 2 ヨーグルトの蓋の改良", time=[1909.44, 1918.19]

**条件分析：**
- `min_duplicate_characters=2`
- Left text="1"，Right首word="1"
- **candidates: []** （空，因为prefix长度1 < min_duplicate_characters=2）
- 单字符特殊策略检查：
  - repeated_char="1"
  - unicode_category="Nd" ❌（不是"Lo"）
  - gap_seconds=0.189，**超出范围**（> max_contiguous_gap_seconds=0.1）

**结果：**
- `prefix_count: 0`
- `reason: ""`
- `decisions_count: 0`
- **未发生任何清理**

---

### 实验B：反事实（min_duplicate_characters=1）

#### Sample 026 (2016年07月N2听力)

**配置变更：**
- `min_duplicate_characters: 1`（从2降到1）

**条件分析：**
- Left text="2"，Right首word="2"
- **candidates: [1]** （prefix长度1 ≥ min_duplicate_characters=1）
- 条件检查：
  - `all_time_overlap: false` （Left time=[1768.626, 1768.647]，Right首word time=[1768.71, 1769.874]，无重叠）
  - `boundary_gap_seconds: 0.063`
  - `contiguous_gap: true` （0 ≤ 0.063 ≤ 0.1）
  - `anomalous_duration: false`
  - `contiguous_timing: true`

**结果：**
- `prefix_count: 1`
- `reason: "exact_boundary_words_with_contiguous_timing"`
- `evidence: ["exact_boundary_words", "contiguous_timing"]`
- **发生清理！**

**清理详情：**
- `deleted_text: "2"` （删除右侧的"2"）
- `deleted_time_range: [1768.71, 1769.874]`
- `time_overlap_seconds: 0.0` （无时间重叠）
- `boundary_gap_seconds: 0.063`

**输出：**
- Left (position 200): 保持不变，text="2"
- Right (position 201): text="用事が終わったらまた来れば"（删除了开头的"2"）
- Right time_range: [1769.874, 1771.4]（start时间更新为删除word后的时间）

**关键观察：**
- ✅ 删除了右侧的重复"2"
- ❌ **左侧的"2"保持不变**（time=[1768.626, 1768.647]，时长21ms）
- ❌ 左侧Word的发音范围未恢复

#### Sample 030 (2015年12月N2听力)

**配置变更：**
- `min_duplicate_characters: 1`

**条件分析：**
- Left text="1"，Right首word="1"
- **candidates: [1]**
- 条件检查：
  - `all_time_overlap: false`
  - `boundary_gap_seconds: 0.189`
  - `contiguous_gap: false` ❌（0.189 > 0.1）
  - `anomalous_duration: false`
  - `contiguous_timing: false` ❌

**结果：**
- `prefix_count: 0`
- `reason: ""`
- `decisions_count: 0`
- **未发生清理**

**关键观察：**
- ❌ 虽然`min_duplicate_characters=1`产生了候选
- ❌ 但boundary_gap=0.189秒超出`max_contiguous_gap_seconds=0.1`
- ❌ 三个时间条件都不满足，仍然无法清理

## 与静态推断的对比

### 静态推断

1. **Sample 026可能触发exact_boundary_words_with_contiguous_timing**，删除右侧数字2，但剩余左侧数字仍为21ms。
2. **Sample 030因为189ms超过100ms**，可能仍然无法清理。

### 实际结果

1. **Sample 026** ✅ 与推断一致
   - 确实触发了`exact_boundary_words_with_contiguous_timing`
   - 确实删除了右侧的"2"
   - 左侧"2"保持21ms时长（time=[1768.626, 1768.647]）

2. **Sample 030** ✅ 与推断一致
   - boundary_gap=0.189秒确实超过0.1秒限制
   - 确实无法清理

### 额外发现

1. **Unicode类别验证有效**：两个样本的重复字符都是ASCII数字（"1"和"2"），Unicode类别为"Nd"而非"Lo"，因此单字符特殊策略在形态分析前就被拒绝。

2. **删除后不恢复左侧范围**：Sample 026删除右侧"2"后，左侧"2"的time_range保持原样（21ms），未自动扩展到完整发音范围。

3. **时间间隔是关键约束**：Sample 030虽然有候选，但189ms的间隔超过了100ms的连续时间阈值，导致无法清理。

## 结论

1. **降低`min_duplicate_characters`从2到1**：
   - ✅ 对Sample 026有效：产生了候选并成功清理
   - ❌ 对Sample 030无效：时间间隔超出限制，仍然无法清理

2. **当前实现的限制**：
   - ASCII数字（Unicode "Nd"）无法通过单字符特殊策略
   - 删除重复Word后不会恢复左侧的发音范围
   - 时间间隔约束（100ms）可能过于严格

3. **验证了历史纠正的正确性**：
   - Sample 026确实是2016年07月N2听力
   - Unicode类别检查确实在形态分析前执行
   - 降低阈值不能保证修复所有样本

## 实验文件

- `experiment_diagnostic.py`: 实验脚本
- `experiment_results.json`: 详细结果数据
- `README.md`: 本报告

## 运行环境

- Python 3.12.0
- 历史运行目录: `output/jlpt-n2/.work/20261113_105032_585579/`
- Manifest: `experiments/boundary-candidate-extraction-20251211-v2/annotation_output_v3/samples_manifest.json`
