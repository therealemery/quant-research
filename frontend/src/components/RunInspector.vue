<script setup lang="ts">
import { computed, watch } from 'vue'
import type { Run } from '@/api/types'
import { useRunQuery } from '@/api/queries'
import { directionLabel, money, percent, ratio, runStatusColor, runStatusLabel, shortTime } from '@/format'
import PipelineStages from '@/components/PipelineStages.vue'

const props = defineProps<{ runId: string }>()
const emit = defineEmits<{ finished: [run: Run] }>()

const query = useRunQuery(() => props.runId)
const run = computed(() => query.data.value)
const pending = computed(() => query.isPending.value)
const errorMessage = computed(() => {
  const error = query.error.value
  return error ? (error instanceof Error ? error.message : '加载运行记录失败') : ''
})

watch(() => run.value?.status, (status, previous) => {
  if (!run.value || !status || status === previous) return
  if (status === 'succeeded' || status === 'failed') emit('finished', run.value)
})
</script>

<template>
  <div class="space-y-5">
    <div v-if="pending" class="space-y-3">
      <USkeleton class="h-6 w-32" />
      <USkeleton class="h-20 w-full" />
      <USkeleton class="h-40 w-full" />
    </div>

    <UAlert v-else-if="errorMessage" color="error" variant="subtle" title="无法加载运行记录" :description="errorMessage" />

    <template v-else-if="run">
      <div>
        <div class="flex flex-wrap items-center gap-2">
          <UBadge :color="runStatusColor(run.status)" variant="subtle" :label="runStatusLabel(run.status)" />
          <UBadge color="neutral" variant="subtle" :label="run.mode === 'llm' ? 'LLM 流水线' : '内置规则'" />
          <span v-if="run.model" class="text-xs text-slate-400">{{ run.model }}</span>
        </div>
        <p class="mt-3 whitespace-pre-wrap rounded-xl bg-slate-50 p-3 text-sm leading-6 text-slate-700">{{ run.prompt }}</p>
        <p class="mt-1 text-xs text-slate-400">
          创建 {{ shortTime(run.created_at) }}<span v-if="run.finished_at"> · 完成 {{ shortTime(run.finished_at) }}</span>
        </p>
      </div>

      <UAlert v-if="run.error" color="error" variant="subtle" title="流水线失败" :description="run.error" />

      <PipelineStages :stages="run.stages" />

      <template v-if="run.result">
        <div class="rounded-xl border border-emerald-200 bg-emerald-50 p-4">
          <h3 class="text-sm font-semibold text-emerald-900">研究结论</h3>
          <p class="mt-2 whitespace-pre-wrap text-sm leading-6 text-emerald-950">{{ run.result.answer }}</p>
        </div>

        <div class="grid grid-cols-2 gap-3">
          <div class="rounded-xl border border-slate-200 p-3">
            <p class="text-xs text-slate-400">总收益</p>
            <p class="mt-1 text-lg font-semibold" :class="run.result.metrics.total_return >= 0 ? 'text-emerald-700' : 'text-red-600'">
              {{ percent(run.result.metrics.total_return) }}
            </p>
          </div>
          <div class="rounded-xl border border-slate-200 p-3">
            <p class="text-xs text-slate-400">最大回撤</p>
            <p class="mt-1 text-lg font-semibold text-red-600">{{ percent(run.result.metrics.max_drawdown) }}</p>
          </div>
          <div class="rounded-xl border border-slate-200 p-3">
            <p class="text-xs text-slate-400">夏普</p>
            <p class="mt-1 text-lg font-semibold">{{ ratio(run.result.metrics.sharpe) }}</p>
          </div>
          <div class="rounded-xl border border-slate-200 p-3">
            <p class="text-xs text-slate-400">交易笔数</p>
            <p class="mt-1 text-lg font-semibold">{{ run.result.metrics.trade_count }}</p>
          </div>
        </div>

        <div class="rounded-xl border border-slate-200 p-4 text-sm">
          <h3 class="font-semibold text-slate-800">策略配置</h3>
          <dl class="mt-3 grid grid-cols-2 gap-3">
            <div>
              <dt class="text-xs text-slate-400">因子</dt>
              <dd class="mt-0.5 font-medium">{{ run.result.factor }}</dd>
            </div>
            <div>
              <dt class="text-xs text-slate-400">方向</dt>
              <dd class="mt-0.5 font-medium">{{ directionLabel(run.result.strategy.direction) }}</dd>
            </div>
            <div>
              <dt class="text-xs text-slate-400">持仓数量</dt>
              <dd class="mt-0.5 font-medium">前 {{ run.result.strategy.top_n }} 只</dd>
            </div>
            <div>
              <dt class="text-xs text-slate-400">调仓周期</dt>
              <dd class="mt-0.5 font-medium">每 {{ run.result.strategy.rebalance_days }} 个交易日</dd>
            </div>
            <div>
              <dt class="text-xs text-slate-400">单边成本</dt>
              <dd class="mt-0.5 font-medium">{{ run.result.strategy.cost_bps }} bp</dd>
            </div>
            <div>
              <dt class="text-xs text-slate-400">初始资金</dt>
              <dd class="mt-0.5 font-medium">{{ money(run.result.strategy.initial_cash) }}</dd>
            </div>
          </dl>
          <p v-if="run.result.rationale" class="mt-3 text-xs leading-5 text-slate-500">{{ run.result.rationale }}</p>
          <UButton
            class="mt-4"
            :to="`/backtests/${run.result.backtest_id}`"
            icon="i-lucide-chart-column"
            label="打开回测与 K 线复盘"
          />
        </div>
      </template>

      <p v-else-if="run.status === 'running' || run.status === 'queued'" class="text-center text-sm text-slate-500">
        流水线正在执行，页面会自动刷新…
      </p>
    </template>
  </div>
</template>
