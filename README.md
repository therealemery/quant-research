# Quant Research

[MIT License](LICENSE) · [发布记录](CHANGELOG.md) · Python 3.11

A 股研究平台。默认演示只使用内置合成数据，不读取真实行情或留出集。

## 快速开始

使用 Python 3.11 标准库即可运行离线演示。无需行情账户、模型密钥或额外依赖。

```sh
git clone https://github.com/therealemery/quant-research.git
cd quant-research
python3.11 -m venv --without-pip .venv
.venv/bin/python -m unittest discover -s tests -q
.venv/bin/python pilot.py
```

演示在临时目录完成预注册、研究、独立终审模拟及日结重放。输出中的 PASS 只表示合成用例通过。真实交易接口不在本版本范围内。可选的 Qlib 和 RD-Agent 集成需要[独立环境](integrations/env/README.md)，系统级隔离验收需要 macOS。

## 本地研究工作台（V1.1）

```sh
.venv/bin/python workbench.py --open
```

也可以双击 `启动工作台.command`。工作台只监听 `127.0.0.1:8765`，账本默认在 `.local/workbench/ledger.sqlite3`，首次启动会写入内置合成样例。使用 `--demo-root 临时目录` 可以在独立账本中试用，`--port` 可更换端口。

- 总览：账本概况、研究族额度、日结证据曲线和临时账本的合成演练。
- 研究计划：新建研究并登记阈值与统计门槛，运行下一轮；中断的试验需确认工作进程退出后填写原因恢复。
- 全部试验：按账本顺序列出所有试验，详情包含逐笔成交、日结曲线、证据摘要；通过开发期判定的候选可在详情中冻结。
- 因子快照：按已登记指纹读取本机 `.local/snapshots/dev/` 中的开发分区，缺失值保持缺失。
- 模型助手：可选配置兼容非流式 Chat Completions 的接口，只在点击测试或生成草案时调用模型。密钥只保存在当前进程内存中，不写账本；模型输出只作为草案，不会自动登记或执行代码。

前端源码在 `frontend/`，使用 Vue 3 + Vite，源码改动后执行以下命令重新生成 `web/` 中的静态产物（构建需 Node.js 22.12+）；只使用工作台不需要安装 Node.js。

```sh
cd frontend
npm install
npm run build
```

工作台的边界与验证方式见[研究说明](docs/workbench.md)。

## 项目文档

[架构与职责](docs/architecture.md) · [开发规范](docs/development.md) · [阶段验收与进度](docs/acceptance.md)

V0.1 至 V1.0 已验收。策略评测、终审和模拟交易只用合成数据，聪明钱因子的数值对照另在一份真实开发快照上复跑过。模型凭证、独立审核人和真实研究规格需要项目负责人决定，列在验收文档末尾。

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

## 开发验证与隔离

`.venv/bin/python -c 'from quantlab.decision import demo; print(demo())'` 展示[滚动切分和判定](docs/validation.md)。[隔离测试](docs/isolation.md)需在支持创建子沙箱的 macOS 终端运行 `.venv/bin/python -IB integrations/check_isolation.py`。仅有候选资格不能进入模拟。

## 调度、看板与模拟演练

```sh
.venv/bin/python research.py --db /tmp/demo.sqlite3 cycle examples/t0-plan.json
.venv/bin/python research.py --db /tmp/demo.sqlite3 freeze demo-t0-gap-100
.venv/bin/python research.py --db /tmp/demo.sqlite3 board > /tmp/board.html
.venv/bin/python pilot.py
```

- `cycle` 按锁定的研究族计划完成[提案、预注册、开发评测、审计和归档](docs/scheduler.md)，中断后可恢复。`freeze` 把研究族锁定在一个候选上并输出冻结候选。
- `board` 把账本渲染成只读的[静态看板](docs/board.md)，列出全部试验和失败原因。
- `pilot.py` 用合成数据演练[冻结候选、独立终审、模拟日结](docs/paper.md)的完整链路，不写日常账本，不连接任何券商。
- 审核者用 `python -m quantlab.final`，模拟操作员用 `python -m quantlab.paper`，其中 `tick` 可交给定时任务。用法见同一文档。
- 判定按研究族的独立假设数折扣显著性，口径见[开发期验证](docs/validation.md)。

## 因子复现与研报草案

以下命令需要按 [integrations/env](integrations/env/README.md) 建好的独立环境和支持创建子沙箱的 macOS 终端，核心流程不依赖它们。

```sh
.venv/bin/python -IB integrations/check_qlib.py
.venv/bin/python -IB integrations/check_rdagent.py
.venv/bin/python -IB integrations/check_real_data.py
.venv/bin/python -IB integrations/check_roles.py
```

- `check_qlib.py` 在合成快照上对照[聪明钱 Q 的本地实现与 Qlib](docs/qlib.md)。
- `check_rdagent.py` 读取同级目录的本地研报，核对[草案的逐项引用](docs/rdagent.md)，不调用模型。
- `check_real_data.py` 从本机 `~/quant-data/clean/` 切出登记过的[真实开发快照](docs/data.md)并复跑同一对照，只输出摘要和误差。
- `check_roles.py` 把演练拆成研究、审核、模拟三个受限进程。它和 `check_isolation.py` 一起验证[隔离约束](docs/isolation.md)，后者同时覆盖外部适配器的沙箱。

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


## 许可与数据

本项目原创代码和文档采用 [MIT](LICENSE) 许可。Qlib、RD-Agent、第三方依赖、研报引文与行情数据按各自许可或授权使用。仓库不分发上游源码、完整研报、真实行情快照、私有账本或模型密钥。示例与回测仅供研究和软件验证。
