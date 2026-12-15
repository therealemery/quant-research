const money = new Intl.NumberFormat('zh-CN', { style: 'currency', currency: 'CNY' })
const count = new Intl.NumberFormat('zh-CN')

/** The ledger stores money in fen. */
export function fenToYuan(value) {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return '—'
  return money.format(Number(value) / 100)
}

export function integer(value) {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return '—'
  return count.format(Number(value))
}

export function tally(counts) {
  const entries = Object.entries(counts || {})
  if (!entries.length) return '无'
  return entries.sort(([a], [b]) => a.localeCompare(b)).map(([key, value]) => `${key} ${value}`).join('，')
}

const statusTones = { COMPLETED: '', ERROR: 'red', INTERRUPTED: 'amber', RUNNING: 'blue' }
const decisionTones = { CANDIDATE: 'green', DEMOTE: 'amber', REJECT: 'red' }

export function statusTone(status) {
  return statusTones[status] ?? ''
}

export function decisionTone(decision) {
  return decisionTones[decision] || ''
}

export function trialReason(trial) {
  if (!trial) return ''
  if (trial.error) return String(trial.error)
  if (Array.isArray(trial.reasons) && trial.reasons.length) return trial.reasons.join('，')
  return ''
}

export function pretty(text) {
  if (text === null || text === undefined) return ''
  if (typeof text === 'string') {
    try {
      return JSON.stringify(JSON.parse(text), null, 2)
    } catch {
      return text
    }
  }
  try {
    return JSON.stringify(text, null, 2)
  } catch {
    return String(text)
  }
}

export function short(text, size = 14) {
  const value = String(text ?? '')
  return value.length > size ? `${value.slice(0, size)}…` : value
}

export function formatQ(value) {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return '—'
  return Number(value).toFixed(6)
}
