# Round 13 诊断脚本遗漏记录

## 遗漏1: 未使用pipeline_cache反序列化函数

**问题**: 
实验脚本中手工实现了`_reconstruct_segment`函数来重建Segment对象，而非使用项目已有的`pipeline_cache._context_from_payload`函数。

**影响**:
- 可能导致反序列化结果与生产环境不一致
- 忽略了pipeline_cache中的验证逻辑
- 增加了维护负担（重复实现）

**正确做法**:
应该直接使用`_context_from_payload(data['context'])`来反序列化整个PipelineContext，包括所有Segment、Sentence和Word对象。

## 遗漏2: single_char_check错误使用参数

**问题**:
在检查单字符特殊策略时，错误地使用了`max_contiguous_gap_seconds`（0.1s）来判断gap是否在范围内，而正确的参数应该是`max_single_character_gap_seconds`（0.25s）。

**代码位置**:
```python
# 错误
gap_in_range = gap_seconds <= self.max_contiguous_gap_seconds

# 正确
gap_in_range = gap_seconds <= self.max_single_character_gap_seconds
```

**影响**:
- 对Sample 030的判断可能不准确
- 单字符特殊策略的时间阈值应该是0.25s而非0.1s

**实际情况**:
- Sample 026: gap=0.063s < 0.25s ✓（在范围内）
- Sample 030: gap=0.189s < 0.25s ✓（也在范围内，但之前误判为超出范围）

**注意**: 
即使Sample 030的gap在0.25s范围内，但由于Unicode类别是"Nd"而非"Lo"，仍然会在形态分析前被拒绝。因此最终结果不受影响，但诊断脚本的逻辑有误。

## 纠正措施

这些问题不需要重新运行Round 13实验，因为：
1. Round 13的核心结论仍然正确（两个样本都无法被默认04a清理）
2. 遗漏2不影响最终结果（Unicode类别检查在时间检查之前）
3. 实验已冻结，不重新执行

## 记录时间

2025-12-13

## 相关文件

- `experiments/round13-overlap-cleaner-baseline/experiment_diagnostic.py`
- `src/jp_learning_platform/infrastructure/overlap_text_cleaner.py`
