# Quant Research

A 股研究平台的第一个可运行原型。当前只验证实验登记、执行和追踪，演示数据为两笔手工构造的正反 T。没有接入行情、模型、券商或留出集。

## 运行

使用 Python 3.11 标准库。在仓库根目录执行以下命令。

```sh
python3.11 -m venv --without-pip .venv
.venv/bin/python research.py register examples/t0.json
.venv/bin/python research.py run demo-t0-001
.venv/bin/python research.py history
.venv/bin/python -m unittest discover -s tests -v
```

相同编号重复登记相同内容不会增加实验。修改假设或费用需换编号。每次运行读取 SQLite 中冻结的配置，先登记 RUNNING，正常执行标记 COMPLETED，Python 异常标记 ERROR。强制中断可能留下 RUNNING。记录存于 .local/research.sqlite3，时间为 UTC。应用层冻结与摘要校验不能阻止直接改库。

模拟交易假设两腿全部成交并已还原，按双边成交金额计算示例费用。只演示相对持有不动的现金差额。COMPLETED 表示运行结束，不能据此判断策略有效。

## 外部组件

upstream.lock 记录两份微软仓库的提交和来源。.upstream/ 下的浅克隆只用于读源码，独立于当前仓库。核心流程无需安装它们。换机器时可按需恢复参考版本。

```sh
mkdir -p .upstream
while read -r revision url; do
  dest=".upstream/$(basename "$url" .git)"
  git clone --no-checkout --depth 1 "$url" "$dest" &&
  git -C "$dest" fetch --depth 1 origin "$revision" &&
  git -C "$dest" checkout --detach "$revision" || break
done < upstream.lock
```

## 后续接入顺序

1. 为短线、底仓做 T 和仓位风控分别登记开发数据范围、代码及数据版本、对照组、交易时间和拒绝条件。开发进程只挂载允许的分区，最终留出集单独管理。
2. 优先接入现有底仓做 T 评测，核对逐笔差价、未还原仓位跨日记账和双倍成本。保留原有策略项目作为独立对照。
3. Qlib 通过独立环境做因子对照。RD-Agent 在单独环境提取论文假设，输出候选规格，限制试验预算。禁止把最终留出集结果用于自动调参。
