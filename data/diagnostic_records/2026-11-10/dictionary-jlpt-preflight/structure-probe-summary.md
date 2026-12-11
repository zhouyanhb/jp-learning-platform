# 两个中文词典包：实际结构探测

2026-11-10，两个已确认包已下载到被忽略的input/dictionaries目录，合计276,979,484字节。仅逐包读取结构；Kaikki流式解压读取，未落盘约1.9GB正文；Jitendex按词条JSON成员读取，没有全包解压或读取/分发图像资源。未查任何学习词，未做覆盖报告或语义判断，未改听力JSON/SRT/生产代码。

## 文件身份

- Kaikki本地SHA256：`600f8dd8050369d614cd39c17d12ab24b8ce8b8bf97c7275f424ace0417220ea`。下载前HEAD和GET修改时间/大小与登记相符，只称本地固定副本，不是发布者认证。
- Jitendex：`9872fc32d05e3f7ea9b5b70a253610e49d99b6eef7db519b96faad1bbec2b678`，与发布者摘要一致，解析前已核对。

## Kaikki

共2,981,622条非空JSONL记录，坏JSON/非对象0；识别137,879条日语记录（本包均lang_code=ja，lang含日语/日語/日本語/Japanese），不是唯一词义数。词头字符串127,929种，有7,350个词头对应多条记录。

实际主字段：word、lang_code、lang、pos、senses，部分有sounds、forms、redirects等。137,879条都有senses；120,979条有非空glosses字段，仅为字段存在，不证明语言/质量或学习词覆盖。74,035条pos=unknown，不能靠严格词性筛掉。sounds见other/roman/ipa等；forms见form/hiragana/tags/source等，其中可能是活用形式，不能把任意读音当原形读音。redirects有14,015条，值为字符串列表；senses另有alt_of/form_of。完整嵌套字段计数见structure-probe.json，尚未制定归一化/重定向匹配规则。

## Jitendex

ZIP471成员，218个term_bank，435,448条均8字段；全部序号为int，211,107个不同正序号，61,629个正序号有多条记录。另138,529条负序号（75,827个不同负值），逐行均伴redirect-glossary；正序号296,919条均不含该结构。75,827个负值取绝对值均可在包内找到正序号。变体或重定向不是无结果/坏ID，不能简单丢弃、取绝对值就宣称验证JMdict身份；仍需按条目/读音/包版本核对。

已遍历的data属性有content/class/code/sentence-key/source/source-type。50,804个带source/source-type的节点全部位于example-sentence，source-type均为tat；这是例句来源，不是中文义项的模型翻译/复校记录。未在本次观察的结构属性中得到逐义项翻译/人工审核标记，不能将包级模型声明伪装为逐项审核。来源声明可从index.json description/attribution及上游README/NOTICE继承，保留依据。完整节点类型和上下文见jitendex-attribute-context.json。

ZIP成员未压缩总大小491,144,304字节只是元数据，本轮没有将其全部解压落盘；不能把压缩下载大小当总内存/索引占用预算。

## 脚本与检查

原附件保存在submitted-probe_dictionary_packages.py；实际运行脚本在experiments/probe_dictionary_packages.py，本轮修订见probe-adjustments.patch。修订要点是解析前检查摘要、拒绝同名ZIP条目、记录完整字段计数、拒绝负样例数、避免bool被算正序号、samples=0不保存释义样例，并补充senses/sounds/forms/redirects的嵌套结构。8项自造数据测试通过，非全套测试。

主交付structure-probe.json由最终版本在两个真实包上运行得到。此前分包结构文件保留作过程记录；jitendex-attribute-inspection.py可复核源属性上下文及负序号重定向关系，只读且不匹配学习词。导出无词典释义样例（仅来源/结构元数据），仍保留上游署名，不据此豁免数据许可。

下载和结构阶段已完成，不要重复下载。下一步才能基于实字段制定覆盖匹配规则；本轮不继续写覆盖脚本，不升JSON版本、不接JLPT或消费端。
