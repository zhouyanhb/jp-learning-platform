# 裸名词话题边界标注 - 第一轮人工听音

## 生成完成

已成功生成可直接播放真实音频并导出人工标注结果的HTML页面。

## 输出文件

- **HTML页面**: `annotation_output/annotation_page.html`
- **音频文件**: `annotation_output/audio/` (40个MP3文件)
  - sample_001.mp3 到 sample_040.mp3

## 样本构成

总计40个样本，分为4个类别：

### 1. 普通盲听样本 (25个)
- 来源: screened_noun_ending_candidates_hist.csv 和 screened_noun_ending_candidates_dec8.csv
- 筛选条件:
  - manual_annotation_status = "unknown"
  - 排除所有2025年12月录音（避免新旧版本重复及已知答案污染）
  - 跨录音随机抽取（固定种子42）

### 2. 独立数字标签控制 (5个)
- 来源: boundary_candidates_dec8.json（原始数据）
- 筛选条件:
  - 左侧或右侧为独立数字标签（如 "5番"、"第5番"、"問題1"）
  - left_noun_ending = True
  - 0 ≤ gap ≤ 1.0秒
- 注意: 由于原始数据中仅找到1条符合条件的记录，实际生成1个样本

### 3. 其他相似边界控制 (10个)
- 来源: screened_noun_ending_candidates_*.csv
- 筛选条件:
  - manual_annotation_status = "unknown"
  - 排除2025年12月录音
  - 优先选择带有否决条件或非零合并分数的边界
  - 随机抽取补充至10个

### 4. 已知目标边界验证 (4个)
- 来源: known_cases_report_dec8.json
- 包含dec8中的四处已知目标边界:
  1. 週末の旅行｜バスが遅れて…… [266→267]
  2. 林さん｜担当してるゲームの開発 [275→276]
  3. 担当してるゲームの開発｜スケジュール通り進んでいますか [276→277]
  4. 小野さん小野さんの卒業論文の締め切り｜来週って言ってたよねなんとかなりそう [285→286]

## 音频截取说明

每个样本的音频包含：
- 左侧完整语句
- 右侧完整语句
- 原始边界间隔
- 前后各2秒的上下文

音频提取范围计算：
- 起始时间: left_end_seconds - 2.0秒
- 结束时间: right_start_seconds + 2.0秒

使用FFmpeg从原始录音文件截取，保持原始音频质量（-acodec copy）。

## HTML页面功能

### 界面元素
- 每个样本显示：
  - 样本编号和录音信息
  - 类别标签（颜色区分）
  - 左右句文本
  - 音频播放器
  - 时间范围和元数据
  - 标注区域（三选一 + 备注）

### 标注选项
- **应该切分**: 边界处应该切开
- **不应该切分**: 边界处不应该切开
- **不确定**: 无法确定

### 导出功能
- 页面右上角"导出标注结果"按钮
- 导出格式: JSON
- 包含字段:
  - sample_id: 样本ID
  - decision: 决策（should_split/should_not_split/uncertain）
  - notes: 备注文本

## 使用方法

1. 在浏览器中打开 `annotation_page.html`
2. 依次播放每个样本的音频
3. 根据听音判断选择决策选项
4. 如有特殊观察，在备注字段记录
5. 完成所有样本后，点击右上角"导出标注结果"按钮
6. 保存JSON文件供后续分析

## 技术细节

- **随机种子**: 42（确保可重现性）
- **音频格式**: MP3（从原始录音直接截取）
- **HTML**: 纯静态页面，无需服务器
- **JavaScript**: 客户端导出标注结果

## 注意事项

1. 所有控制候选均为待人工确认样本，不预设为应切开
2. 已知目标边界作为验证组，用于检验标注一致性
3. 数字标签控制样本用于验证标签排除逻辑的正确性
4. 普通盲听样本已排除所有已知案例和冻结案例

## 文件清单

```
annotation_output/
├── annotation_page.html    # 主标注页面
└── audio/
    ├── sample_001.mp3     # 样本1音频
    ├── sample_002.mp3     # 样本2音频
    ├── ...
    └── sample_040.mp3     # 样本40音频
```

---

生成时间: 2026-12-12  
生成脚本: `generate_annotation_html.py`  
数据版本: boundary-candidate-extraction-20251211-v2
