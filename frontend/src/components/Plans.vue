<script setup>
import { computed, reactive } from 'vue'
import { deskAction, store } from '../store'
import { notify } from '../ui'
import { openNew, openRecover } from '../actions'
import { decisionTone, short, statusTone } from '../format'

const plans = computed(() => store.state?.plans ?? [])
const busy = reactive({})

function info(plan) {
  return (store.state?.families ?? []).find((family) => family.name === plan.family) || null
}

function remaining(plan) {
  const family = info(plan)
  return family ? family.remaining : plan.max_trials
}

function used(plan) {
  return Math.max(0, (plan.max_trials || 0) - remaining(plan))
}

function canRun(plan) {
  const family = info(plan)
  return Boolean(family) && !family.frozen && !family.statuses?.RUNNING
    && family.remaining > 0 && !busy[plan.family]
}

function thresholds(plan) {
  const values = (plan.variants || []).map((variant) => variant.threshold_bps)
  return values.length ? `${values.join(' / ')} bp` : '—'
}

async function runPlan(plan) {
  busy[plan.family] = true
  try {
    const result = await deskAction('run', { family: plan.family })
    const stopped = {
      candidate: '发现候选，已停止该研究族。',
      budget_exhausted: '试验额度已用完。',
    }[result.stopped]
    notify(`研究族 ${plan.family}：${stopped || '本轮运行完成。'}`)
  } catch (error) {
    notify(error.message)
  } finally {
    busy[plan.family] = false
  }
}
</script>

<template>
  <div>
    <div class="title">
      <h1>研究计划</h1>
      <p>每个研究族登记后即锁定假设、阈值、试验预算与统计门槛。运行会消耗一次预算，失败和中断都不退还。</p>
    </div>

    <div v-if="!plans.length" class="notice">
      还没有研究计划。
      <button class="link" type="button" @click="openNew()">新建研究</button>
    </div>

    <section v-for="plan in plans" :key="plan.family" class="panel">
      <div class="pad">
        <div class="row">
          <div>
            <h2>{{ plan.source }}</h2>
            <p>{{ plan.hypothesis }}</p>
          </div>
          <span class="tag">{{ plan.family }}</span>
        </div>

        <div class="tags">
          <span v-if="info(plan)?.frozen" class="tag green" :title="info(plan).frozen">已冻结 {{ short(info(plan).frozen, 26) }}</span>
          <span v-else class="tag">未冻结</span>
          <span v-if="info(plan)?.statuses?.RUNNING" class="tag blue">有中断待恢复</span>
          <span v-for="(value, key) in info(plan)?.statuses || {}" :key="'s-' + key" class="tag" :class="statusTone(key)">
            {{ key }} {{ value }}
          </span>
          <span v-for="(value, key) in info(plan)?.decisions || {}" :key="'d-' + key" class="tag" :class="decisionTone(key)">
            {{ key }} {{ value }}
          </span>
        </div>

        <div class="facts">
          <div class="kv"><span>阈值</span><strong>{{ thresholds(plan) }}</strong></div>
          <div class="kv"><span>数据 / 对照</span><strong>{{ plan.dataset }} / {{ plan.benchmark }}</strong></div>
          <div class="kv"><span>统计门槛</span><strong>t ≥ {{ plan.min_t }}，周期 ≥ {{ plan.min_periods }}，DSR ≥ {{ plan.min_dsr }}</strong></div>
          <div class="kv"><span>试验预算</span><strong>已用 {{ used(plan) }} / {{ plan.max_trials }}，剩余 {{ remaining(plan) }}</strong></div>
        </div>

        <div class="actions">
          <button class="primary" type="button" :disabled="!canRun(plan)" @click="runPlan(plan)">
            {{ busy[plan.family] ? '运行中…' : '运行下一轮' }}
          </button>
          <button v-if="info(plan)?.statuses?.RUNNING" type="button" @click="openRecover(plan.family)">
            恢复中断试验
          </button>
          <span class="sub">开发期候选需到试验详情中核对证据后冻结。</span>
        </div>
      </div>
    </section>
  </div>
</template>
