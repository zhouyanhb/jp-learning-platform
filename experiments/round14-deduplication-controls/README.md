# Round 14: 最小去重验证集

## 目标

建立最小去重验证集，为下一步声学证据实验服务。复用已有5个人工标注样本，新增最多4个负对照。

## 已有样本（5个）

从冻结的`samples_manifest.json`读取：

### 一次发音对应两个重复文本（2个）
- **Sample 026**: 2016年07月N2听力_nov13_27b37ae6_200_201
  - Left: "2", Right: "2 用事が終わったらまた来れば"
  - Category: numeric_label_control
  
- **Sample 030**: 2015年12月N2听力_nov13_f1538b61_331_332
  - Left: "1", Right: "1 ヨーグルトの味の評判 2 ヨーグルトの蓋の改良"
  - Category: numeric_label_control

### 真实数字，必须保留（3个）
- **Sample 028**: 2014年12月N2听力_nov13_663f6743_295_296
  - Left: "2", Right: "え、食欲なかったの?"
  - Category: numeric_label_control
  
- **Sample 031**: 2012年12月N2听力_nov13_d3e30053_333_334
  - Left: "1", Right: "今休むのは難しいよね"
  - Category: other_similar_boundary_control
  
- **Sample 038**: 2012年12月N2听力_nov13_d3e30053_361_362
  - Left: "3", Right: "ようやく雨、弱まってきたんですね。"
  - Category: other_similar_boundary_control

## 新增候选（4个）

在历史运行的04_homophone_resolution产物中筛选，优先复用已有人工标注样本及音频。

### 负对照类型1：实际朗读重复数字（2个）

#### Sample 101: 2016年07月N2听力 [280, 281]
- **Left**: "2" (time: 2349.245-2349.266)
- **Right**: "2 店のインテリアを変える" (time: 2349.33-2352.11)
- **Alignment gap**: 0.064s
- **04a清理**: ❌ 否
- **原因**: 与026相似的数字重复模式
- **音频**: 需要提取 2347.33s - 2354.11s

#### Sample 102: 2019年12月N2听力 [278, 279]
- **Left**: "1" (time: 1733.851-1733.872)
- **Right**: "1 留学の後もずっと?すごいね" (time: 1734.04-1737.539)
- **Alignment gap**: 0.168s
- **04a清理**: ❌ 否
- **原因**: 数字重复，左侧为独立数字
- **音频**: 需要提取 1731.872s - 1739.539s

### 负对照类型2：实际朗读重复普通日语文字（2个）

#### Sample 103: 2016年07月N2听力 [36, 37]
- **Left**: "ありがとうございます" (time: 247.47-247.83)
- **Right**: "ございます早速やってみます 女の先生はこの後まず何をしますか" (time: 247.89-259.91)
- **Alignment gap**: 0.06s
- **04a清理**: ✅ 是
- **清理详情**: 删除"ございます"，reason=exact_boundary_words_with_contiguous_timing
- **音频**: 需要提取 245.83s - 261.91s

#### Sample 104: 2010年12月N2听力 [452, 453]
- **Left**: "ちょっと人が多そうだね" (time: 2599.371-2600.928)
- **Right**: "そうだね" (time: 2601.436-2602.087)
- **Alignment gap**: 0.508s
- **04a清理**: ❌ 否
- **原因**: 日语文字重复，"そうだね"跨Segment
- **音频**: 需要提取 2597.928s - 2604.087s

## 候选筛选方法

1. 扫描所有录音的`04_homophone_resolution.json`
2. 寻找跨Segment的重复文本（左侧最后word与右侧首word重复）
3. 排除已知的5个人工标注样本
4. 优先选择与026、030相似的跨Segment重复文本形式
5. 不根据confidence、极短时长或时间接近直接认定是真实重复

## 技术细节

### 反序列化方法
使用项目已有`pipeline_cache._context_from_payload`函数反序列化真实Segment、Sentence和Word对象。

### 04a清理检查
对每个候选调用`AuditableOverlapTextCleaner.clean()`（生产配置：min_duplicate_characters=2），记录是否会被清理。

### 音频提取
由于原始完整录音不在工作目录中，需要人工提取以下音频片段：
- 每个候选提取左右Segment前后各2秒的上下文
- 输出格式：MP3，16kHz，单声道

## 输出文件

- `new_samples_manifest.json`: 新增4个候选的manifest条目
- `enriched_candidates.json`: 候选的完整信息（包括Segment、Sentence、Word时间范围）
- `complete_deduplication_set.json`: 完整的9个样本集合（5个已有+4个新增）
- `all_candidates.json`: 所有筛选出的候选（108个）
- `text_repeat_candidates.json`: 文本重复候选（194个）

## 限制与说明

1. **音频文件**: 新增候选的音频需要人工从原始录音提取
2. **人工标注**: 新增候选标记为`manual_annotation_status: pending`，不自动赋予正确标签
3. **uncertain候选**: 对于无法确定的候选，不自动赋予标签，等待人工听音判断
4. **不修改生产代码**: 所有操作使用独立脚本，不修改生产代码
5. **不调整04a阈值**: 使用生产默认配置
6. **不重新运行ASR/CTC/Pipeline**: 仅读取已有产物

## 下一步

1. 人工提取4个新增候选的音频文件
2. 人工听音判断每个候选是否为真实重复
3. 为新增候选建立人工标注
4. 基于完整验证集进行声学证据实验

## 实验环境

- 历史运行目录: `output/jlpt-n2/.work/20261113_105032_585579/`
- Manifest: `experiments/boundary-candidate-extraction-20251211-v2/annotation_output_v3/samples_manifest.json`
- 输出目录: `experiments/round14-deduplication-controls/`
