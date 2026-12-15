# Quant Research

A 股研究平台。默认演示只使用内置合成数据，不读取真实行情或留出集。

## 项目文档

[架构与职责](docs/architecture.md) · [开发规范](docs/development.md) · [阶段验收与进度](docs/acceptance.md)

## 合成适配器验收

`.venv/bin/python research.py adapters` 一次输出[底仓做 T](docs/t0.md)、[短线篮子](docs/basket.md)和[仓位风控](docs/risk.md)的逐日结果。输入固定，命令不写实验账本。

## 实验账本

需要 Python 3.11 标准库。首次使用可执行 `python3.11 -m venv --without-pip .venv`。在仓库根目录运行：

```sh
.venv/bin/python research.py register examples/t0-budget.json
.venv/bin/python research.py run demo-t0-002
.venv/bin/python research.py summary demo-t0-cost
.venv/bin/python research.py history
.venv/bin/python -m unittest discover -s tests -v
```

- 实验编号 id 锁定规格。family 表示同一研究问题，首次登记锁定整组 max_trials。示例共 3 次，每次 run 都消耗一次，失败、中断和改编号重试均不退还。再次 register 不消耗次数。来源 source 必填。系统不能自动识别故意改换研究族的同一假设。
- 旧账本首次连接自动增量迁移。旧记录缺失的快照哈希保持为空。原 demo-t0-001 和历史无研究族记录仅为兼容保留，不纳入新预算。日常账本在 .local/research.sqlite3，时间为 UTC。可在子命令之前使用 `--db 文件路径` 指向独立实验账本。
- 仅在确认工作进程已退出后运行 `.venv/bin/python research.py interrupt 试验序号 --reason "核实原因"`。此操作关闭遗留的 RUNNING 记录，不终止进程。
- COMPLETED 表示程序完成。演示假设两腿全部成交并已还原，按双边成交金额计算示例费用，仅验证相对持有不动的现金差额。没有真实成交或策略准入结论。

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
