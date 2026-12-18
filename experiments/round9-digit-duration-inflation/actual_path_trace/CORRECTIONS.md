# Round 9 勘误说明

## 修正内容

基于已捕获的JSON数据，对Round 9分析进行以下修正：

### 1. 首帧分类修正

**原分析错误**：将首帧（frame 0）统计为blank stay帧

**正确分类**：首帧是首个token的change帧
- 原因：路径从空状态开始，第一个点必然是change（从无token到第一个token）
- 不应归类为blank stay

### 2. sample_026正确组成

**原分析**：58个blank帧，0个change帧

**修正后**：
- **1个change帧**（frame 0）：token_index=0, blank_prob=0.9999, token_prob=1.248965e-11
- **57个blank stay帧**（frames 1-57）：blank_prob≈1.0, token_prob≈1e-15
- 总计：58帧（1 change + 57 stays）

### 3. sample_030正确组成

**原分析**：59个blank帧，0个change帧

**修正后**：
- **1个change帧**（frame 0）：token_index=0, blank_prob=0.3994, token_prob=1.290507e-06
- **58个blank stay帧**（frames 1-58）：blank_prob≈1.0, token_prob≈1e-15
- 总计：59帧（1 change + 58 stays）

### 4. 首帧目标字符概率

**sample_026**：
- Frame 0: token_prob = **1.248965e-11**
- 这不是blank概率，而是目标字符"2"的首次出现概率

**sample_030**：
- Frame 0: token_prob = **1.290507e-06**
- 这是目标字符"1"的首次出现概率

### 5. 得分来源修正

**原结论**：0.983得分主要来自blank dominance

**修正结论**：0.983得分主要来自**blank stay帧**的累积
- 1个change帧贡献极低（1e-11或1e-06）
- 57-58个blank stay帧贡献接近1.0
- 平均分 = (极低值 + 57~58 × 1.0) / 58~59 ≈ 0.983

### 6. Trellis核对限制

**原声明**："根据真实trellis及emission，逐路径点验证stay/change"

**限制说明**：原脚本**未保存完整trellis矩阵**，仅捕获了：
- trellis_shape: [140, 15] for sample_026
- trellis_shape: [438, 26] for sample_030
- 无法逐点核对trellis中每个状态的值

**正确声明**：验证基于backtrack返回的path和emission矩阵，而非完整trellis

### 7. 字符索引修正

**原方法**：使用原始句子文本作为transcript

**修正方法**：应以实际捕获的merge_repeats结果中的transcript为准
- sample_026: 句子文本 = "2 用事が終わったらまた来れば"
- 但merge_repeats可能产生不同的token序列
- 后续分析应使用captured_data中的实际transcript

---

## 修正后的关键数据

| 指标 | sample_026 | sample_030 |
|------|-----------|-----------|
| 首帧类型 | change | change |
| 首帧token_prob | 1.248965e-11 | 1.290507e-06 |
| 首帧blank_prob | 0.999926 | 0.399399 |
| Change帧数 | 1 | 1 |
| Blank stay帧数 | 57 | 58 |
| 总帧数 | 58 | 59 |
| 最终得分 | 0.982759 | 0.983051 |
| 得分主要来源 | 57个blank stay | 58个blank stay |

---

## 结论修正

原分析关于CTC collapse的核心结论**仍然成立**：
- 路径在句首数字token处停留58-59帧
- 目标token概率极低（1e-15级别）
- Blank概率主导（≈1.0）

但需要修正：
1. 首帧是change而非stay
2. 得分来自blank stay帧的累积，而非所有帧
3. 无法声称逐点核对了trellis
4. 字符索引应基于实际transcript而非原始句子
