# 中文释义来源核对（2026-11-10）

> 当前进度：两个已确认数据包已下载并完成真实结构探测；未做学习词匹配、覆盖报告、JSON格式或生产功能修改。下文“未下载”等描述保留其原阶段含义，以[真实包结构结果](../data/diagnostic_records/2026-11-10/dictionary-jlpt-preflight/structure-probe-summary.md)为最新状态，不要重复下载。

产品决定：用户明确选择首版中文释义，先核对许可清楚的中文来源。不是对用户群的推测，也不默认英文回退。本轮只查看上游页面、README/NOTICE/许可和下载说明，没有下载词典数据包、写代码、查询学习词或修改JSON；下列覆盖/结构信息为上游说明，尚未本地核验。

## 可进入下一步评估的来源

|来源|许可与来历|可获得形式|本轮决定/限制|
|---|---|---|---|
|中文维基词典日语词条，经Kaikki/Wiktextract提取|[示例词条页脚](https://zh.wiktionary.org/wiki/%E8%81%9E%E3%81%8F)注明文本CC BY-SA4.0并链接附加条款；[Wikimedia条款第7节](https://foundation.wikimedia.org/wiki/Policy:Terms_of_Use#7._Licensing_of_Content)规定署名、修改标识和具体页面/导入内容条款核对。来源是中文词条内容，不是把英文释义现场翻译|[Kaikki中文站原始提取页](https://kaikki.org/zhwiktionary/rawdata.html)给出中文释义JSONL、dump日期及提取版本；本次页面标2026-11-01dump/11-02提取，压缩约229.1MB，未下载|首选覆盖测量候选，尚未定为生产词典；提取存在缺漏/错误，需保留页面、版本、语言、词性和义项来源。不可把社区内容都称为人工审定|
|greyindex/jitendex-yomitan-zh|[LICENSE](https://raw.githubusercontent.com/greyindex/jitendex-yomitan-zh/main/LICENSE)声明默认CC BY-SA4.0，另有[NOTICE](https://raw.githubusercontent.com/greyindex/jitendex-yomitan-zh/main/NOTICE.md)的JMdict/Tatoeba等上游要求|[README](https://github.com/greyindex/jitendex-yomitan-zh)提供Yomitan发布包、校对记录和摘要，说明保留JMdict ID|备选而非默认启用；README明确中文由模型生成/复校，不是Jitendex官方中文版，也没有全量人工核验。保留机器翻译来源标识，不把模型审读次数当准确率；版本和实际包结构尚未核验|

选择中文维基词典作为首个覆盖候选，是依据可追溯的中文条目和许可，而非测得覆盖或质量较好。若分布不足，报告缺口，不自动混入机器译文或英文补满。

## 需要避开的混淆

- `kaikki.org/dictionary/Japanese/`来自英文版维基词典，不能当作中文释义库；应从`zhwiktionary`取日语内容。当前后处理列表中“日语”和“日語”分组并存，数量不能相加成独立词数，也不能只取一个分组而声称覆盖完整。优先核对原始提取中的日语语言标识；后处理数据被上游标记为deprecated，不作为默认新接入格式。
- 许可证清楚不等于抽取质量或释义正确。当前未检验原始包的字段、日语语言标识、读音完整率、义项和重定向处理，也未核验归档内容是否还含需额外处理的来源；页面示例只证明确有中文释义，不能证明2025-12覆盖。
- 词典引用需要“数据源＋包版本/摘要＋本包条目标识”；中文维基词典不自带可直接套用的JMdict ID，义项序号也不是跨版本稳定ID。缺可靠映射时，JLPT记未关联，不通过词头相同强行继承等级。
- 其他聚合库即使仓库显示MIT/Unlicense，也不能代替逐项上游数据许可核对。例如jamdict-cn展示MIT而README称继承JMdict，且中文为LLM译文；Japanese-Chinese-thesaurus说明整合多个来源，尚未逐一核对来源包。本轮不采用，未下载。
- 词典分包和听力JSON仅存ID仍是首选工程结构，不构成听力内容许可必定独立的法律保证。许可副本、署名、修改说明和数据更新按具体来源落实；首版仅释义，不顺带引入例句、音频或图像等额外材料。

## 下一步边界

若启动覆盖测量，先固定实际下载地址、dump/提取版本和文件SHA，完整性检查后只筛日语记录，报告词条/读音/可用中文义项/重定向等规模。再对已暴露的2025-12可点击学习词输出条目匹配、多个候选、未找到、无法查询/错误的分布；出现次数与唯一查询键分开、跨cue不重复计数、组成词命中不冒充整词。报告是中文词典覆盖观察，不是释义准确率。

当前没有下载授权或执行承诺，未改1.8输出、未定1.9、不接消费端。需先确认上述数据源/包的下载范围，再写查询代码和报告；不用新增音频或听审材料。

## 实际文件清单补充

[名称、版本、大小和摘要状态](../data/diagnostic_records/2026-11-10/dictionary-jlpt-preflight/download-file-list.md)已从下载页面、发布API及HTTP HEAD核对；只读取校验文本，没有下载词典包。Jitendex中文release真实可访问，词典ZIP36,703,585字节且公布SHA256。Kaikki的中文站确有现成提取，但未弃用原始包240,275,899字节包含多种语言，需下载后筛日语；已弃用日语后处理两组分别36,216,746和90,547,237字节。尚未找到Kaikki发布者SHA，不冒充已冻结不可变包。

本层中文释义不替代JMdict身份/读音与JLPT关联层。若后续比较两源，必须单独计中文可用性、歧义、交集和JMdict/JLPT关联；机器翻译义项保留来源，不能与人工核验状态混同。草案优先级不是排除另一个来源，也不自动授权下载。
