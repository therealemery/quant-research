<script setup>
import { computed, ref, watch } from 'vue'
import { deskAction, store } from '../store'
import { closeDialog } from '../actions'
import { notify } from '../ui'
import { decisionTone, fenToYuan, pretty, statusTone } from '../format'
import Modal from './Modal.vue'
import CurveChart from './CurveChart.vue'

const props = defineProps({
  number: { type: Number, required: true },
})

const trial = computed(() => (store.state?.trials ?? []).find((item) => item.number === props.number) || null)
const family = computed(() => {
  const name = trial.value?.family
  return (store.state?.families ?? []).find((item) => item.name === name) || null
})
const frozenToThis = computed(() => Boolean(trial.value) && family.value?.frozen === trial.value.spec_id)
const frozenToOther = computed(() => Boolean(family.value?.frozen) && !frozenToThis.value)
const isCandidate = computed(() => trial.value?.decision === 'CANDIDATE')

const tab = ref('curve')
const confirmFreeze = ref(false)
const freezeBusy = ref(false)
const actionError = ref('')

watch(() => props.number, () => {
  tab.value = 'curve'
  confirmFreeze.value = false
  actionError.value = ''
})

const curveLast = computed(() => {
  const curve = trial.value?.curve
  return curve && curve.length ? curve[curve.length - 1] : null
})
const detailsText = computed(() => (trial.value?.details ? pretty(trial.value.details) : ''))
const evidence = computed(() => {
  const item = trial.value
  if (!item) return []
  return [
    ['规格', item.spec_sha256],
    ['控制器代码', item.code_sha256],
    ['数据', item.data_sha256],
    ['评测器', item.evaluator_sha256],
    ['判定归档', item.decision_sha256],
  ].map(([label, value]) => ({ label, value: value || '未记录' }))
})

async function freeze() {
  freezeBusy.value = true
  actionError.value = ''
  try {
    const result = await deskAction('freeze', { id: trial.value.spec_id })
    confirmFreeze.value = false
    notify(`候选 ${result.spec_id} 已冻结。`)
  } catch (error) {
    actionError.value = error.message
  } finally {
    freezeBusy.value = false
  }
}
</script>

<template>
  <Modal @close="closeDialog">
    <template v-if="trial">
      <div class="row">
        <div>
          <h2>试验 {{ trial.number }}</h2>
          <p>{{ trial.spec_id }} · {{ trial.family || '无研究族' }}</p>
        </div>
        <button class="close" type="button" aria-label="关闭" @click="closeDialog">×</button>
      </div>

      <div class="tags">
        <span class="tag" :class="statusTone(trial.status)">{{ trial.status }}</span>
        <span v-if="trial.decision" class="tag" :class="decisionTone(trial.decision)">{{ trial.decision }}</span>
        <span v-if="frozenToThis" class="tag green">已冻结</span>
        <span v-else-if="frozenToOther" class="tag amber">其他候选已冻结</span>
      </div>

      <div v-if="trial.error" class="notice error"><span class="wrap">{{ trial.error }}</span></div>
      <div v-else-if="trial.reasons?.length" class="notice">判定原因：{{ trial.reasons.join('，') }}</div>
      <div v-else-if="trial.decision === 'CANDIDATE'" class="notice">
        通过开发期判定，核对证据后可冻结为候选。
      </div>

      <div class="tabs" role="tablist" aria-label="试验证据">
        <button
          type="button"
          role="tab"
          :aria-selected="tab === 'curve'"
          :class="{ chosen: tab === 'curve' }"
          @click="tab = 'curve'"
        >日结曲线</button>
        <button
          type="button"
          role="tab"
          :aria-selected="tab === 'fills'"
          :class="{ chosen: tab === 'fills' }"
          @click="tab = 'fills'"
        >逐笔成交 {{ trial.fills?.length ?? 0 }}</button>
        <button
          type="button"
          role="tab"
          :aria-selected="tab === 'details'"
          :class="{ chosen: tab === 'details' }"
          @click="tab = 'details'"
        >原始输出</button>
      </div>

      <div v-if="tab === 'curve'">
        <template v-if="trial.curve?.length">
          <div class="chart-wrap trial-plot">
            <CurveChart :points="trial.curve" />
          </div>
          <div class="tags">
            <span class="tag">{{ trial.curve.length }} 个交易日</span>
            <span class="tag">期末累计 {{ fenToYuan(curveLast?.increment) }}</span>
            <span class="tag">持有不动 {{ fenToYuan(curveLast?.hold) }}</span>
          </div>
        </template>
        <p v-else class="sub">没有可核验的日结曲线。</p>
      </div>

      <div v-else-if="tab === 'fills'">
        <div v-if="trial.fills?.length" class="table-scroll fill-scroll">
          <table>
            <thead>
              <tr>
                <th>日期</th>
                <th>时间</th>
                <th>动作</th>
                <th>数量（股）</th>
                <th>价格</th>
                <th>费用</th>
                <th>现金</th>
                <th>持股</th>
                <th>可卖</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(fill, index) in trial.fills" :key="index">
                <td>{{ fill.day }}</td>
                <td>{{ String(fill.hhmm).padStart(4, '0') }}</td>
                <td>{{ fill.restoring ? '还原' : '开仓' }}</td>
                <td>{{ fill.quantity }}</td>
                <td>{{ fenToYuan(fill.price) }}</td>
                <td>{{ fenToYuan(fill.fee) }}</td>
                <td>{{ fenToYuan(fill.cash) }}</td>
                <td>{{ fill.shares }}</td>
                <td>{{ fill.sellable }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p v-else class="sub">没有可核验的逐笔成交。</p>
      </div>

      <div v-else>
        <pre v-if="trial.details">{{ detailsText }}</pre>
        <p v-else class="sub">没有保存的输出。</p>
      </div>

      <div v-if="isCandidate" class="actions">
        <template v-if="frozenToThis">
          <span class="tag green">已冻结 {{ trial.spec_id }}</span>
        </template>
        <template v-else-if="family && !family.frozen">
          <template v-if="confirmFreeze">
            <span class="sub">冻结后该研究族停止试验，候选指纹交给独立终审，且不能在界面撤销。</span>
            <button class="primary" type="button" :disabled="freezeBusy" @click="freeze">
              {{ freezeBusy ? '冻结中…' : '确认冻结' }}
            </button>
            <button type="button" :disabled="freezeBusy" @click="confirmFreeze = false">取消</button>
          </template>
          <template v-else>
            <button class="primary" type="button" @click="confirmFreeze = true">冻结为候选</button>
            <span class="sub">冻结前请核对规格、数据与判定指纹。</span>
          </template>
        </template>
        <template v-else-if="frozenToOther">
          <span class="sub">该研究族已冻结另一个候选。</span>
        </template>
        <template v-else>
          <span class="sub">该试验没有自己的可冻结研究族。</span>
        </template>
      </div>
      <p v-if="actionError" class="error-text" role="alert">{{ actionError }}</p>

      <div class="evidence">
        <h3>证据与版本</h3>
        <div v-for="row in evidence" :key="row.label" class="kv">
          <span>{{ row.label }}</span>
          <code class="hash">{{ row.value }}</code>
        </div>
      </div>

      <p class="sub modal-foot">
        时间为账本 UTC 记录：开始 {{ trial.started_at || '—' }}，结束 {{ trial.finished_at || '—' }}。
      </p>
    </template>
    <template v-else>
      <div class="row">
        <h2>试验不存在</h2>
        <button class="close" type="button" aria-label="关闭" @click="closeDialog">×</button>
      </div>
      <p>没有找到这次试验，可能账本已经刷新。</p>
    </template>
  </Modal>
</template>
