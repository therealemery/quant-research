export type RunStatus = 'queued' | 'running' | 'succeeded' | 'failed'
export type StageStatus = 'pending' | 'running' | 'succeeded' | 'failed'

export interface Stage {
  key: string
  title: string
  status: StageStatus
  summary: string
  details: unknown
  error: string | null
  started_at: string | null
  finished_at: string | null
}

export interface Strategy {
  type?: 'factor_blend' | 'factor_rank' | 'factor_threshold' | 'trend_following' | string
  factor?: string
  components?: { factor: string; direction: 'high' | 'low' }[]
  direction?: 'high' | 'low'
  top_n?: number
  percentile?: number
  short_window?: number
  long_window?: number
  rebalance_days: number
  cost_bps: number
  initial_cash: number
}

export interface Metrics {
  source?: string
  source_label?: string
  scope?: ResearchScope
  total_return: number
  annualized_return: number | null
  volatility: number
  sharpe: number | null
  max_drawdown: number
  trade_count: number
  buy_count: number
  sell_count: number
  benchmark_return: number
  excess_return: number
  initial_cash: number
  final_equity: number
  start: string
  end: string
  days: number
}

export interface RunResult {
  kind?: 'research' | 'chat' | 'clarify' | 'factor' | 't0'
  study?: Record<string, unknown>
  answer: string
  backtest_id?: string
  factor?: string | null
  strategy?: Strategy
  metrics?: Metrics
  understanding?: { objective: string; horizon: number; rationale: string }
  rationale?: string
}

export interface Run {
  id: string
  prompt: string
  status: RunStatus
  mode: 'llm' | 'heuristic' | string
  model: string
  created_at: string
  finished_at: string | null
  stages: Stage[]
  result: RunResult | null
  error: string | null
}

export interface FactorEvaluation {
  name: string
  label: string
  category: string
  description: string
  horizon: number
  mean_ic: number | null
  std_ic: number | null
  icir: number | null
  positive_ratio: number | null
  days: number
  observations: number
}

export interface EquityPoint {
  date: string
  equity: number
  benchmark: number
}

export interface Trade {
  date: string
  code: string
  side: 'buy' | 'sell'
  price: number
  quantity: number
  value: number
  fee: number
}

export interface BacktestSummary {
  id: string
  run_id: string
  created_at: string
  strategy: Strategy
  metrics: Metrics
}

export interface Backtest extends BacktestSummary {
  equity: EquityPoint[]
  trades: Trade[]
}

export interface Bar {
  day: string
  open: number
  high: number
  low: number
  close: number
  volume: number
}

export interface Review {
  code: string
  codes: string[]
  bars: Bar[]
  trades: Trade[]
  strategy: Strategy
  start: string
  end: string
}

export interface ResearchScope {
  start: string
  end: string
  codes: string[]
}

export interface DataCatalog {
  symbols: number
  days: number
  daily_bars: number
  first_day: string
  last_day: string
  minute_bars: number
  minute_first_day: string
  minute_last_day: string
  partitions: number
  files?: { name: string; files: number; bytes: number }[]
}

export interface DataOverview {
  catalog?: DataCatalog
  scope?: ResearchScope
  source: string
  source_label: string
  seeded_at: string
  symbols: number
  days: number
  first_day: string
  last_day: string
  daily_bars: number
  minute_bars: number
  factor_names: string[]
  factor_rows: number
  codes: string[]
}

export interface ModelView {
  configured: boolean
  verified: boolean
  base: string
  model: string
  revision: string
}

export interface Overview {
  conversation_routing?: boolean
  data: DataOverview
  model: ModelView
  runs: number
  backtests: number
}
