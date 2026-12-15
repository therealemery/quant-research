# 本地研究工作台 V1.2

## 启动

工作台需要 Python 3.11 和 [requirements-workbench.txt](../requirements-workbench.txt) 中的依赖。仓库的 `.venv` 可能由 `--without-pip` 创建，安装依赖可用以下任一方式：

```sh
.venv/bin/python -m ensurepip --upgrade
.venv/bin/python -m pip install -r requirements-workbench.txt

# 或者：
uv pip install --python .venv/bin/python -r requirements-workbench.txt
```

启动 FastAPI 服务并打开浏览器：

```sh
.venv/bin/python -m server.cli --open
```

macOS 也可以双击仓库根目录的 `启动工作台.command`。服务只绑定 `127.0.0.1`，默认端口 8765。参数：

- `--port` 更换端口；
- `--data-root 目录` 使用独立数据目录，默认 `.local/workbench`；
- `--source auto|snapshot|synthetic` 控制首次建库的数据来源。`auto` 在本机存在已登记开发快照时使用快照，否则使用内置合成数据。

首次启动会在数据目录中生成 `parquet/minute_bars.parquet`、`parquet/daily_bars.parquet`、`parquet/factors.parquet`、DuckDB 目录 `quant.duckdb` 和 SQLite 数据库 `backtests.sqlite3`。数据建好后重复启动直接复用；删除 `manifest.json` 或 `--source` 改变可重新建库。

## 面板能做什么

在 **研究对话** 输入自然语言后，后端启动一条流水线并在后台执行，页面通过 TanStack Query 轮询运行状态。步骤固定为：

1. **理解任务**：配置模型时由 LLM 提取研究目标、预测期与理由；未配置时使用内置默认值。
2. **因子评估**：DuckDB 从 Parquet 中读取因子值和日线，计算每个因子对未来收益的横截面 IC、ICIR、正 IC 比例与覆盖率。
3. **策略设计**：配置模型时由 LLM 从当前可用因子中选择一个因子，设置方向、持仓数、调仓周期与单边成本；只允许固定模板：按因子值排序，做多前 N 只，等权，下一交易日开盘调仓。后端用允许列表校验后再执行。
4. **回测执行**：后端在本地日线上回测，结果和逐笔成交写入 SQLite，模型不执行代码。
5. **结论报告**：配置模型时由 LLM 根据真实回测指标写中文总结；未配置时使用内置模板。

未配置模型时流水线仍能跑通，但 `mode` 标为 `heuristic`，页面显示“内置规则”。配置模型后 `mode` 为 `llm`，当前模型名记录在运行里，密钥不记录。

- **因子库**：选择预测期查看平均 IC 和说明；IC 只用于开发期筛选。
- **回测记录**：列出历史回测；详情页用 ECharts 展示策略权益与等权基准，用 KLineChart 展示日线和买卖点标注。
- **模型设置**：配置兼容非流式 Chat Completions 的接口根地址、模型名和 API 密钥，可测试连接或清除配置。密钥只保存在后端进程内存中。

## 数据与回测口径

- 行情和因子值：Parquet 存储，DuckDB 通过视图查询；日线和因子值均为本地数据，不联网下载。
- 运行、回测、逐笔成交和净值曲线：SQLite `backtests.sqlite3`，每轮研究的阶段状态也在这里。
- 因子：从日线派生的 `momentum_10`、`reversal_5`、`volatility_10`，以及从已登记开发快照计算的 `smart_money_q`（仅使用快照时存在）。缺失值不补。
- IC 口径：因子值在 t 日与 t+h 日收益的横截面 Pearson 相关（h 为预测期）。IC 计算可以使用未来收益，因为它是研究评估；策略信号只使用 t-1 日已收盘的因子值，在 t 日开盘调仓，避免信号使用同一天收盘后的信息。
- 回测是简化的长仓等权排序组合：按 100 股整手成交，单边成本为成交金额乘以 `cost_bps / 10000`；未模拟涨跌停、停牌、T+1、申赎限制、盘口和真实撮合。它只用于验证本地流水线和软件行为，不构成策略准入或收益承诺。

## 接口

- `GET /api/health`
- `GET /api/overview`：数据结构、模型配置状态、运行与回测数量
- `GET /api/factors?horizon=5`：因子评估
- `GET /api/runs`、`POST /api/runs`、`GET /api/runs/{id}`：创建与查询研究运行（流水线在后台线程执行）
- `GET /api/backtests`、`GET /api/backtests/{id}`、`GET /api/backtests/{id}/review?code=...`
- `GET /api/model`、`POST /api/model`、`DELETE /api/model`、`POST /api/model/test`
- 其余路径由 FastAPI 回退到 `web/index.html`，供 Vue Router history 模式使用；`/assets` 是静态资源。

`POST /api/model` 在接口根地址不变且密钥留空时会沿用当前内存中的密钥；更换根地址必须重新提供密钥，除非目标为本机地址（`localhost`、`127.0.0.1`、`::1`）的 HTTP 接口。模型输出经过字段与类型校验，失败时一次重试后把错误写入运行记录。

## 前端开发

前端使用 Vue 3 + TypeScript + Vite + Vue Router + Pinia + Nuxt UI + TanStack Query + ECharts + KLineChart。仓库运行工作台不需要 Node.js；只有构建前端时需要 Node.js 22.12+。

```sh
cd frontend
npm install
npm run dev       # 开发服务，/api 代理到 127.0.0.1:8765
npm run typecheck
npm run build     # 产物写入 ../web
```

`frontend/components.d.ts` 和 `frontend/auto-imports.d.ts` 是 Nuxt UI 的 Vite 插件生成的类型声明，随源码提交。`web/` 是构建产物，需要一起提交。生产页面使用严格 CSP，图标通过 `@iconify-json/lucide` 在构建时打包，不在运行时访问 Iconify 或 CDN。

## 验证

```sh
.venv/bin/python -m unittest discover -s tests -q
```

后端测试使用临时目录和合成种子，覆盖数据建库与复用、因子评估、流水线成功和失败落库、模型配置不泄露密钥、模型 LLM 结构化调用、前端实际构建产物存在和 SPA 回退。前端另用 `npm run typecheck`、`npm run build` 检查；无头 Chrome 在临时快照库上走通研究对话、回测详情（ECharts + KLineChart 买卖点）、回测列表、因子库、模型配置、测试连接和 LLM 流水线。浏览器检查不调用真实模型、不连接券商。
