# 中文来源实际文件清单（2026-11-10）

本轮仅查原站页面、发布API、HTTP HEAD及225字节校验文本，没有下载词典正文/ZIP，没有写查询代码。下列bytes来自Content-Length或GitHub发布附件API，MiB按1048576换算；页面的MB显示是近似值。

|文件|版本|精确字节／MiB|范围|下载页面|
|---|---|---:|---|---|
|`raw-wiktextract-data.jsonl.gz`|zhwiktionary dump2026-11-01 / extraction2026-11-02; mutable URL|240,275,899／229.14|all languages; Japanese must be filtered after download；非弃用原始格式|[上游页面](https://kaikki.org/zhwiktionary/rawdata.html)|
|`kaikki.org-dictionary-日语.jsonl`|dump2026-11-01 / extraction2026-11-02; mutable URL|36,216,746／34.54|Japanese display-language group 日语; not complete combined Japanese corpus；已弃用后处理格式|[上游页面](https://kaikki.org/zhwiktionary/%E6%97%A5%E8%AF%AD/index.html)|
|`kaikki.org-dictionary-日語.jsonl`|dump2026-11-01 / extraction2026-11-02; mutable URL|90,547,237／86.35|Japanese display-language group 日語; overlaps with other display-language group unknown；已弃用后处理格式|[上游页面](https://kaikki.org/zhwiktionary/%E6%97%A5%E8%AA%9E/index.html)|
|`jitendex-yomitan-zh-full-review-dedup-20260927.zip`|v2026.08.11-zh.4; released2026-09-27; upstreamJitendex2026-08-11|36,703,585／35.00|Japanese dictionary with community machine-translated Chinese; actual internal structure not opened；社区版本|[上游页面](https://github.com/greyindex/jitendex-yomitan-zh/releases/tag/v2026.08.11-zh.4)|

## 校验值与冻结限制

Jitendex词典ZIP发布页、附件API和SHA256SUMS文本三处一致：

```text
9872fc32d05e3f7ea9b5b70a253610e49d99b6eef7db519b96faad1bbec2b678
```

这是上游声明，未下载ZIP，尚未做实际字节校验。另有`jitendex-zh-review-details-20260927.zip`7,972,139字节（7.60MiB）及225字节`SHA256SUMS.txt`；审计附件不是词典，暂不列入拟下载范围。实际URL及元数据见download-file-list.json/download-metadata.json。

Kaikki页面和HEAD未发现SHA256；没有把ETag当内容摘要。文件URL会滚动更新，dump日期和Last-Modified不是不可变包身份，所以当前还不能声称已完成摘要冻结。未来若获准下载，可记录本地摘要和原站元数据，但本地摘要不能替代发布者提供的独立完整性校验。没有只取日语的未弃用原始包在本轮页面中得到确认；完整原始包须下载约240.3MB后筛日语，不能把筛后大小写成下载大小。两个已弃用分组不能直接相加成去重覆盖。无需自行从维基转储重新运行提取，但现成包格式与日语筛选字段仍待核验。

## 来源链与比较口径补充

中文维基释义不替代JMdict身份层；若JLPT表按JMdict ID关联，仍需核验对应JMdict ID、写法/读音及版本。Jitendex中文上游声称保留JMdict身份，可减少映射工作，但实际包未打开，不能认定链接/义项适用性已验证；也不必预设必须额外下载整份英文释义包，先看中文包实际保留了什么。维基与JMdict的关联保留多个候选/未关联，不按词头强配。

两条来源都有CC BY-SA相关义务，文件分开不构成许可独立保证；按实际内容/版本分别保留出处与条款。机器译文来源应在义项层保留或从包级明确继承，不能伪标人工核验；维基社区内容同样不默认每条已人工审定。

下一份报告范围可同时列两源：相同去重查询集合，各源中文释义可用/多个条目/无结果/不可用等互斥状态，以及两者“都有、仅A、仅B、都无”的交叉统计；候选歧义和只命中组成词另列。与JMdict/JLPT关联的覆盖另算，不能由中文命中直接推出。本轮只补实际文件证据，不起草或执行查询实现，不批准包下载。
