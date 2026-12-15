import type { Metrics, Strategy } from '@/api/types'

export type UiColor = 'primary' | 'secondary' | 'success' | 'info' | 'warning' | 'error' | 'neutral'

const currency = new Intl.NumberFormat('zh-CN', {
  style: 'currency',
  currency: 'CNY',
  maximumFractionDigits: 2,
})

const decimal = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 })

export function percent(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—'
  return `${(value * 100).toFixed(digits)}%`
}

export function ratio(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—'
  return value.toFixed(digits)
}

export function number(value: number | null | undefined, digits = 3): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—'
  return value.toFixed(digits)
}

export function money(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—'
  return currency.format(value)
}

export function integer(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—'
  return decimal.format(value)
}

export function shortTime(value: string | null | undefined): string {
  if (!value) return '—'
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return new Intl.DateTimeFormat('zh-CN', {
    month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false,
  }).format(parsed)
}

export function pretty(value: unknown): string {
  if (value === null || value === undefined) return ''
  try {
    return JSON.stringify(value, null, 2)
  } catch {
    return String(value)
  }
}

export function runStatusColor(status: string): UiColor {
  if (status === 'succeeded') return 'success'
  if (status === 'failed') return 'error'
  if (status === 'running') return 'info'
  return 'neutral'
}

export function runStatusLabel(status: string): string {
  return ({ queued: '排队中', running: '运行中', succeeded: '已完成', failed: '失败' } as Record<string, string>)[status] ?? status
}

export function stageStatusColor(status: string): UiColor {
  if (status === 'succeeded') return 'success'
  if (status === 'failed') return 'error'
  if (status === 'running') return 'info'
  return 'neutral'
}

export function directionLabel(direction: string): string {
  return direction === 'high' ? '高值优先' : '低值优先'
}

export function strategyTypeLabel(type: string | undefined): string {
  return ({
    factor_blend: '多因子等权组合',
    factor_rank: '因子排序组合',
    factor_threshold: '因子分位阈值',
    trend_following: '双均线趋势',
  } as Record<string, string>)[type ?? 'factor_rank'] ?? type ?? '策略'
}

export function strategyDetail(strategy: Strategy): string {
  if (strategy.type === 'factor_blend') {
    return strategy.components?.map(item => item.factor + '（' + directionLabel(item.direction) + '）').join(' + ') || '—'
  }
  const kind = strategy.type ?? 'factor_rank'
  if (kind === 'trend_following') {
    return `${strategy.short_window}/${strategy.long_window} 日均线`
  }
  const direction = strategy.direction ? ` · ${directionLabel(strategy.direction)}` : ''
  const tail = kind === 'factor_threshold' ? ` · 前 ${strategy.percentile}%` : ''
  return `${strategy.factor ?? '—'}${direction}${tail}`
}

export function dataSource(metrics: Metrics): string {
  return metrics.source_label || metrics.source || '旧版本数据'
}
