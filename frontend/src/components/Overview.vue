<script setup>
import { computed, ref, watch } from 'vue'
import { request } from '../api'
import { store } from '../store'
import { notify } from '../ui'
import { go, openNew, openTrial } from '../actions'
import {
  decisionTone, fenToYuan, integer, pretty, short, statusTone,
} from '../format'
import CurveChart from './CurveChart.vue'

const families = computed(() => store.state?.families ?? [])
const trials = computed(() => store.state?.trials ?? [])
const totalBudget = computed(() => families.value.reduce((sum, item) => sum + (item.max_trials || 0), 0))
const remaining = computed(() => families.value.reduce((sum, item) => sum + (item.remaining || 0), 0))
const candidates = computed(() => trials.value.filter((trial) => trial.decision === 'CANDIDATE').length)
const frozen = computed(() => families.value.filter((item) => item.frozen).length)
const failed = computed(() => trials.value.filter((trial) => trial.status === 'ERROR' || trial.status === 'INTERRUPTED').length)

const curveTrials = computed(() => trials.value.filter((trial) => Array.isArray(trial.curve) && trial.curve.length))
const selectedNumber = ref(null)
const selected = computed(() => {
  const list = curveTrials.value
  return list.find((trial) => trial.number === selectedNumber.value) || list[list.length - 1] || null
})
watch(curveTrials, (list) => {
  if (!list.some((trial) => trial.number === selectedNumber.value)) {
    selectedNumber.value = list.length ? list[list.length - 1].number : null
  }
}, { immediate: true })

const selectedLast = computed(() => {
  const curve = selected.value?.curve
  return curve && curve.length ? curve[curve.length - 1] : null
})

function familyPercent(family) {
  if (!family.max_trials) return 0
  return Math.max(0, Math.min(100, ((family.remaining || 0) / family.max_trials) * 100))
}

const pilot = ref(null)
const pilotBusy = ref(false)
const pilotRows = computed(() => {
  const result = pilot.value
  if (!result) return []
  return [
    ['终审判定', result.final_review?.verdict ?? '—'],
    ['二次终审', result.final_review?.second_attempt ?? '—'],
    ['日结重放', `${result.paper?.replayed_days ?? '—'} 天`],
    ['模拟成交', `${integer(result.paper?.fills)} 笔`],
    ['现金增量', fenToYuan(result.paper?.increment)],
    ['重复事件去重', integer(result.paper?.duplicates_ignored)],
    ['实盘通道', result.paper?.live_venue ?? '—'],
    ['账本暂停', result.paper?.paused ? '是' : '否'],
  ]
})

async function runPilot() {
  pilotBusy.value = true
  try {
    pilot.value = await request('pilot', {})
    notify('合成演练完成，结果来自临时账本。')
  } catch (error) {
    notify(error.message)
  } finally {
    pilotBusy.value = false
  }
}
</script>

<template>
  <div>
    <div class="title">
      <h1>研究工作区</h1>
      <p>本地账本、开发期证据与因子快照的只读视图；实验只在合成数据上运行，不连接券商，也不发送真实订单。</p>
    </div>

    <section class="metrics" aria-label="账本概况">
      <div class="metric">
        <span>研究族</span>
        <strong>{{ families.length }}</strong>
        <small>已冻结 {{ frozen }}</small>
      </div>
      <div class="metric">
        <span>试验记录</span>
        <strong>{{ trials.length }}</strong>
        <small>失败或中断 {{ failed }}</small>
      </div>
      <div class="metric">
        <span>剩余额度</span>
        <strong>{{ remaining }}</strong>
        <small>总预算 {{ totalBudget }} 次</small>
      </div>
      <div class="metric">
        <span>开发期候选</span>
        <strong>{{ candidates }}</strong>
        <small>候选不等于终审通过</small>
      </div>
    </section>

    <div class="split">
      <section class="panel">
        <div class="caption">
          <div class="row">
            <div>
              <h2>日结证据曲线</h2>
              <p>相对持有不动的累计增量，按合成账本逐日核对。</p>
            </div>
            <select
              v-if="curveTrials.length"
              :value="selected?.number"
              aria-label="选择试验"
              @change="selectedNumber = Number($event.target.value)"
            >
              <option v-for="trial in curveTrials" :key="trial.number" :value="trial.number">
                试验 {{ trial.number }} · {{ trial.spec_id }}
              </option>
            </select>
          </div>
        </div>
        <div class="chart-wrap">
          <CurveChart v-if="selected" :points="selected.curve" />
          <p v-else class="sub">还没有可核验的日结曲线。</p>
        </div>
        <div v-if="selected" class="chart-foot">
          <span class="tag" :class="statusTone(selected.status)">{{ selected.status }}</span>
          <span v-if="selected.decision" class="tag" :class="decisionTone(selected.decision)">{{ selected.decision }}</span>
          <span class="sub">期末累计 {{ fenToYuan(selectedLast?.increment) }}</span>
          <button class="link" type="button" @click="openTrial(selected.number)">查看逐笔证据</button>
        </div>
      </section>

      <section class="panel">
        <div class="pad">
          <div class="row">
            <h2>研究族额度</h2>
            <button class="link" type="button" @click="go('plans')">研究计划</button>
          </div>
          <p>登记时锁定总试验次数，失败、中断和重试都计入额度。</p>
          <div v-if="families.length">
            <div v-for="family in families" :key="family.name" class="family-line">
              <div class="row">
                <strong class="wrap">{{ family.name }}</strong>
                <span class="sub">{{ family.remaining }} / {{ family.max_trials }}</span>
              </div>
              <div class="track" aria-hidden="true">
                <div :style="{ width: familyPercent(family) + '%' }"></div>
              </div>
              <div class="tags">
                <span v-if="family.frozen" class="tag green" :title="family.frozen">已冻结 {{ short(family.frozen, 22) }}</span>
                <span v-for="(value, key) in family.statuses" :key="'s-' + key" class="tag" :class="statusTone(key)">
                  {{ key }} {{ value }}
                </span>
                <span v-for="(value, key) in family.decisions" :key="'d-' + key" class="tag" :class="decisionTone(key)">
                  {{ key }} {{ value }}
                </span>
              </div>
            </div>
          </div>
          <div v-else>
            <p>还没有研究族。</p>
            <button class="primary" type="button" @click="openNew()">＋ 新建研究</button>
          </div>
        </div>
      </section>
    </div>

    <section class="panel">
      <div class="pad">
        <div class="row">
          <div>
            <h2>合成演练</h2>
            <p>在临时账本中走完冻结候选、独立终审与模拟日结，不写日常工作台账本，也不连接券商。</p>
          </div>
          <button type="button" :disabled="pilotBusy" @click="runPilot">
            {{ pilotBusy ? '演练中…' : '运行合成演练' }}
          </button>
        </div>
        <template v-if="pilot">
          <div class="pilot-grid">
            <div v-for="[label, value] in pilotRows" :key="label" class="kv">
              <span>{{ label }}</span>
              <strong class="wrap">{{ value }}</strong>
            </div>
          </div>
          <div class="notice">
            演练只验证合成账本链路，PASS 不代表真实策略获得收益或通过准入。
          </div>
          <details>
            <summary>查看原始演练结果</summary>
            <pre>{{ pretty(pilot) }}</pre>
          </details>
        </template>
      </div>
    </section>
  </div>
</template>
