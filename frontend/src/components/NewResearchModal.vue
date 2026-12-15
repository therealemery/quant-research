<script setup>
import { reactive, ref } from 'vue'
import { request } from '../api'
import { store } from '../store'
import { closeDialog, go } from '../actions'
import { notify } from '../ui'
import Modal from './Modal.vue'

const props = defineProps({
  prefill: { type: Object, default: null },
})

const initialThresholds = Array.isArray(props.prefill?.thresholds) && props.prefill.thresholds.length
  ? props.prefill.thresholds
  : [100, 300]

const form = reactive({
  title: props.prefill?.title ?? '',
  hypothesis: props.prefill?.hypothesis ?? '',
  thresholds: initialThresholds.join(', '),
  max_trials: Math.max(3, Math.min(100, initialThresholds.length)),
  min_t: 2,
  min_periods: 40,
  min_dsr: 0.95,
})

const error = ref('')
const saving = ref(false)

function parseThresholds(text) {
  const parts = String(text).split(/[\s,，、]+/).filter(Boolean)
  if (!parts.length || parts.length > 20) throw new Error('请填写 1 至 20 个阈值。')
  const values = parts.map((part) => {
    if (!/^\d+$/.test(part)) throw new Error('阈值必须是整数基点，例如 100, 300。')
    const value = Number(part)
    if (value < 1 || value > 2000) throw new Error('阈值应在 1 至 2000 bp。')
    return value
  })
  if (new Set(values).size !== values.length) throw new Error('阈值不能重复。')
  return values
}

function buildPayload() {
  const title = form.title.trim()
  if (!title) throw new Error('请填写研究标题。')
  if (title.length > 120) throw new Error('研究标题不能超过 120 字。')
  const hypothesis = form.hypothesis.trim()
  if (!hypothesis) throw new Error('请填写可证伪假设。')
  if (hypothesis.length > 2000) throw new Error('假设不能超过 2000 字。')
  const thresholds = parseThresholds(form.thresholds)
  if (!Number.isInteger(form.max_trials) || form.max_trials < thresholds.length || form.max_trials > 100) {
    throw new Error(`最大试验次数需为 ${thresholds.length} 至 100 的整数。`)
  }
  if (typeof form.min_t !== 'number' || !Number.isFinite(form.min_t) || form.min_t <= 0) {
    throw new Error('最小 t 值必须大于 0。')
  }
  if (!Number.isInteger(form.min_periods) || form.min_periods < 2 || form.min_periods > 60) {
    throw new Error('最少周期需为 2 至 60 的整数。')
  }
  if (typeof form.min_dsr !== 'number' || !Number.isFinite(form.min_dsr)
    || form.min_dsr <= 0 || form.min_dsr >= 1) {
    throw new Error('最小 DSR 必须大于 0 且小于 1。')
  }
  return {
    title,
    hypothesis,
    thresholds,
    max_trials: form.max_trials,
    min_t: form.min_t,
    min_periods: form.min_periods,
    min_dsr: form.min_dsr,
  }
}

async function submit() {
  error.value = ''
  let payload
  try {
    payload = buildPayload()
  } catch (problem) {
    error.value = problem.message
    return
  }
  saving.value = true
  try {
    const result = await request('create', payload)
    closeDialog()
    notify(`研究族 ${result.family} 已登记，共 ${result.plan.variants.length} 个候选阈值。`)
    await store.load().catch(() => {})
    go('plans')
  } catch (problem) {
    error.value = problem.message
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <Modal @close="closeDialog">
    <div class="row">
      <div>
        <h2>新建研究</h2>
        <p>登记后即锁定研究族的阈值、试验预算与统计门槛。</p>
      </div>
      <button class="close" type="button" aria-label="关闭" @click="closeDialog">×</button>
    </div>

    <form @submit.prevent="submit">
      <div class="notice">
        当前工作台只登记内置合成数据（synthetic-t0-sessions-v1）上的底仓做 T 实验，不接入真实行情，也不生成订单。
      </div>

      <label>
        研究标题
        <input v-model="form.title" maxlength="120" placeholder="例如：早盘偏离回归做 T" required>
      </label>
      <label>
        可证伪假设
        <textarea
          v-model="form.hypothesis"
          rows="3"
          maxlength="2000"
          placeholder="写清信号、对照和判定口径。"
          required
        ></textarea>
      </label>
      <label>
        阈值（基点，用逗号或空格分隔，1–2000）
        <input v-model="form.thresholds" placeholder="100, 300">
      </label>

      <div class="two">
        <label>
          最大试验次数
          <input v-model.number="form.max_trials" type="number" min="1" max="100" step="1" required>
        </label>
        <label>
          最小 t 值
          <input v-model.number="form.min_t" type="number" min="0.01" step="any" required>
        </label>
        <label>
          最少周期
          <input v-model.number="form.min_periods" type="number" min="2" max="60" step="1" required>
        </label>
        <label>
          最小 DSR
          <input v-model.number="form.min_dsr" type="number" min="0.01" max="0.99" step="any" required>
        </label>
      </div>

      <p v-if="error" class="error-text" role="alert">{{ error }}</p>
      <div class="tools">
        <button type="button" @click="closeDialog">取消</button>
        <button class="primary" type="submit" :disabled="saving">
          {{ saving ? '登记中…' : '登记研究计划' }}
        </button>
      </div>
    </form>
  </Modal>
</template>
