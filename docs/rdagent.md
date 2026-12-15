# 研报草案与 RD-Agent V0.5

第一条只用标准库和合成页面。第二条需要 [独立环境](../integrations/env/README.md) 中的 RD-Agent 以及同级目录的本地研报，输出即可审阅草案。

```sh
.venv/bin/python -m unittest discover -s tests -p test_proposal.py -v
.venv/bin/python -IB integrations/check_rdagent.py
```

## 草案格式

草案是一份 JSON，字段固定，多一个少一个都拒绝。示例见 [smart-money-draft.json](../examples/smart-money-draft.json)。

| 字段 | 内容 |
| --- | --- |
| id、source、hypothesis、variables | 编号，来源标题、文件 SHA256 和页数，假设，公式符号含义 |
| claims | 逐项主张。每项有字段名、取值、页码和原文引句，字段名不得重复 |
| deviations | 对某项主张的有意改动，写明新值和理由 |
| undetermined | 原文没有交代的口径，写成待定问题 |
| challenges | 质疑。可附页码和引句，也可不附 |
| code | 生成的实现代码或空 |

## 门禁

`quantlab.proposal.review(draft, pages, source_sha256)` 的页面文本和文件摘要由可信调用方从原文件读出，不取自草案。结论只有 REVIEWABLE 和 BLOCKED 两种，附全部原因。它不批准策略，通过只表示这份草案可以交给人审。

- 引句去掉空白后必须出现在所注页码的文本中，长度不少于 6 个字符。找到后记录所在行号。找不到记 missing_citation。
- 数值型取值必须出现在引句的数字里，文本型取值必须是引句的一部分，否则记 unsupported_value。把窗口写成 5 而引句是 10 个交易日即属此类。
- formula、universe、rebalance、cost、sample_period 五项必须在主张或待定中出现其一，缺少记 missing_field，两边都有记 conflict。
- 要改参数只能写进 deviations。此时类别由程序判为 variant，否则为 replication，草案不能自称复现。改动须指向已有主张、取值确有不同并写明理由。
- 质疑不能为空。待定项和质疑原样带入结果。
- 代码只做静态筛查，平台不执行它。math 和 statistics 以外的导入、open、eval、getattr 一类名称以及下划线开头的属性访问都记入原因。RD-Agent 惯用的 `pd.read_hdf` 读行情写法会被拦下。静态筛查不能证明代码无害，将来若要运行生成代码，须放进 [研究子进程的沙箱](isolation.md)。

## RD-Agent 的作用

`integrations/rdagent_draft.py` 只在锁定的 RD-Agent 环境运行。它用 RD-Agent 的文档读取器逐页取出文本，按固定规则列出文中所有形如 `名称 = 表达式` 的公式，并把草案装入 RD-Agent 的因子任务结构以确认格式可用。全程不调用模型。脚本在 [适配器沙箱](isolation.md) 里运行，除自己的环境外只获准读这一份研报，不能联网。

2026-12-15 对开源证券《聪明钱因子模型的2.0版本》的结果：文件摘要 58c76a8a…2b6d4d，12 页。9 项主张全部定位到页和行，9 个待定项和 5 条质疑保留，结论 REVIEWABLE，类别 replication。读取器另列出 8 处草案未引用的公式，其中 `S3 = |R| / ln(V)` 对应待定项 s_variant。引句改写、窗口改为 5、附带读 HDF 行情的代码三份错误草案均为 BLOCKED。

## 局限

主张、待定项和质疑由人或 Agent 撰写，本阶段没有让模型从研报自动提取。接入模型需要凭证和单独授权，届时模型产出的草案走同一道门禁。门禁只核对引句存在和取值相符，不能判断引句是否支持假设，也不能发现原文本身的错误。扫描版或公式为图片的研报取不出文本，会全部记为缺引用。
