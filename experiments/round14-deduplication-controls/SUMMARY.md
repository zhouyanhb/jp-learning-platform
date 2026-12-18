# Round 14 完成总结

## 已完成工作

### 1. 复用已有5个人工标注样本
从冻结的`samples_manifest.json`读取：
- **026, 030**: 一次发音对应两个重复文本
- **028, 031, 038**: 真实数字，必须保留

### 2. 新增4个负对照候选

在历史运行的04_homophone_resolution产物中筛选，选择与026、030相似的跨Segment重复文本形式：

**数字重复候选（2个）**:
- Sample 101: 2016年07月N2听力 [280, 281] - "2"重复，gap=0.064s
- Sample 102: 2019年12月N2听力 [278, 279] - "1"重复，gap=0.168s

**文本重复候选（2个）**:
- Sample 103: 2016年07月N2听力 [36, 37] - "ございます"重复，gap=0.06s（04a会清理）
- Sample 104: 2010年12月N2听力 [452, 453] - "そうだね"重复，gap=0.508s

### 3. 记录完整信息

对每个新增候选记录：
- 原始样本身份及来源文件
- 01与04阶段左右完整文本
- Word及Sentence时间范围
- 对齐间隔及原始ASR间隔
- 现有04a是否会清理

### 4. 使用正确方法

- ✅ 使用项目已有`pipeline_cache._context_from_payload`反序列化
- ✅ 不根据confidence、极短时长或时间接近直接认定是真实重复
- ✅ 对于无法确定的候选，标记为pending，不自动赋予正确标签

## 输出文件

所有输出到`experiments/round14-deduplication-controls/`：

1. **complete_deduplication_set.json**: 完整的9个样本集合（5个已有+4个新增）
2. **new_samples_manifest.json**: 新增4个候选的manifest条目
3. **enriched_candidates.json**: 候选的完整信息（包括Segment、Sentence、Word时间范围）
4. **README.md**: 详细报告
5. **round13_diagnostic_notes.md**: Round 13诊断脚本遗漏记录

## 限制

1. **音频提取**: 新增候选的音频需要人工从原始录音提取（原始完整录音不在工作目录中）
2. **人工标注**: 新增候选标记为`manual_annotation_status: pending`
3. **不修改生产代码**: 所有操作使用独立脚本
4. **不调整04a阈值**: 使用生产默认配置
5. **不重新运行ASR/CTC/Pipeline**: 仅读取已有产物

## Round 13诊断脚本遗漏（已记录）

1. 实际使用手工`_reconstruct_segment`，而非已有`_context_from_payload`
2. `single_char_check`错误使用`max_contiguous_gap_seconds`，正确参数应为`max_single_character_gap_seconds`

这些问题不需要重新运行Round 13，因为：
- 核心结论仍然正确
- 遗漏2不影响最终结果（Unicode类别检查在时间检查之前）
- 实验已冻结

## 下一步

1. 人工提取4个新增候选的音频文件
2. 人工听音判断每个候选是否为真实重复
3. 为新增候选建立人工标注
4. 基于完整验证集进行声学证据实验

## 实验完成时间

2025-12-13

## 验证清单

- ✅ 复用已有5个人工标注样本
- ✅ 新增最多4个负对照（实际是4个）
- ✅ 通过冻结的manifest读取真实stable_id及录音身份
- ✅ 候选与026、030具有相似的跨Segment重复文本形式
- ✅ 不根据confidence、极短时长或时间接近直接认定是真实重复
- ✅ 使用项目已有pipeline_cache反序列化函数
- ✅ 记录新增候选的完整信息
- ✅ 标记uncertain候选为pending
- ✅ 输出到指定目录
- ✅ 不修改生产代码
- ✅ 不调整04a阈值
- ✅ 不新增Stage
- ✅ 不实现自动删除规则
- ✅ 不重新运行ASR、CTC或完整Pipeline
- ✅ 不重复已有五个样本的听音
- ✅ 不启动子代理
- ✅ 不安装依赖

**Round 14完成！**
