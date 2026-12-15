<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useBacktestQuery, useOverviewQuery, useReviewQuery, useRunQuery } from '@/api/queries'
import { dataSource, directionLabel, money, percent, ratio, shortTime, strategyDetail, strategyTypeLabel } from '@/format'
import EquityChart from '@/components/EquityChart.vue'
import KlineReview from '@/components/KlineReview.vue'

const props = defineProps<{ id: string }>()

const query = useBacktestQuery(() => props.id)
const overview = useOverviewQuery()
const backtest = computed(() => query.data.value)
const pending = computed(() => query.isPending.value)
const errorMessage = computed(() => {
  const error = query.error.value
  return error ? (error instanceof Error ? error.message : '加载回测记录失败') : ''
})
const runId = computed(() => backtest.value?.run_id ?? null)
const runQuery = useRunQuery(runId)
const rationale = computed(() => runQuery.data.value?.result?.rationale ?? '')

const initialCodes = computed(() => overview.data.value?.data.codes ?? [])
const selectedCode = ref('')
let codeInitialized = false
watch(() => props.id, () => {
  codeInitialized = false
  selectedCode.value = ''
})
watch([backtest, initialCodes], ([value, codes]) => {
  if (codeInitialized || !value) return
  const code = value.trades[0]?.code ?? value.metrics.scope?.codes[0] ?? codes[0]
  if (!code) return
  codeInitialized = true
  selectedCode.value = code
}, { immediate: true })

const review = useReviewQuery(() => props.id, selectedCode)
const reviewData = computed(() => review.data.value)
const search = ref('')
const availableCodes = computed(() => {
  const symbols = reviewData.value?.codes ?? initialCodes.value
  const filter = search.value.trim().toUpperCase()
  return Array.from(new Set([selectedCode.value, ...symbols.filter(code => code.includes(filter)).slice(0, 80)])).filter(Boolean)
})
const reviewPending = computed(() => review.isPending.value)
const reviewError = computed(() => {
  const error = review.error.value
  return error ? (error instanceof Error ? error.message : '加载复盘数据失败') : ''
})
</script>

<template>
  <div class="space-y-5">
    <div class="flex flex-col justify-between gap-3 md:flex-row md:items-start">
      <div>
        <UButton to="/backtests" color="neutral" variant="ghost" size="xs" icon="i-lucide-arrow-left" label="返回回测记录" />
        <h2 class="mt-2 text-2xl font-semibold tracking-tight text-slate-900">回测详情</h2>
        <p class="mt-1 font-mono text-xs text-slate-400">{{ id }}</p>
      </div>
      <div v-if="backtest" class="flex flex-wrap items-center gap-2">
        <UBadge color="neutral" variant="subtle" :label="dataSource(backtest.metrics)" />
        <UBadge color="primary" variant="subtle" :label="strategyTypeLabel(backtest.strategy.type)" />
        <UBadge color="neutral" variant="subtle" :label="strategyDetail(backtest.strategy)" />
        <UBadge color="neutral" variant="subtle" :label="`创建于 ${shortTime(backtest.created_at)}`" />
      </div>
    </div>

    <UAlert v-if="errorMessage" color="error" variant="subtle" title="无法加载回测记录" :description="errorMessage">
      <template #actions>
        <UButton size="xs" color="error" variant="soft" label="重试" @click="query.refetch()" />
      </template>
    </UAlert>

    <div v-else-if="pending" class="space-y-4">
      <div class="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <USkeleton v-for="index in 4" :key="index" class="h-24 w-full" />
      </div>
      <USkeleton class="h-[360px] w-full" />
    </div>

    <template v-else-if="backtest">
      <section class="grid grid-cols-2 gap-3 lg:grid-cols-4" aria-label="回测指标">
        <div class="rounded-2xl border border-slate-200 bg-white p-4">
          <p class="text-xs text-slate-400">总收益</p>
          <p class="mt-1.5 text-xl font-semibold" :class="backtest.metrics.total_return >= 0 ? 'text-emerald-700' : 'text-red-600'">
            {{ percent(backtest.metrics.total_return) }}
          </p>
          <p class="mt-1 text-xs text-slate-400">{{ backtest.metrics.start }} 至 {{ backtest.metrics.end }}</p>
        </div>
        <div class="rounded-2xl border border-slate-200 bg-white p-4">
          <p class="text-xs text-slate-400">超额收益（相对等权基准）</p>
          <p class="mt-1.5 text-xl font-semibold" :class="backtest.metrics.excess_return >= 0 ? 'text-emerald-700' : 'text-red-600'">
            {{ percent(backtest.metrics.excess_return) }}
          </p>
          <p class="mt-1 text-xs text-slate-400">基准 {{ percent(backtest.metrics.benchmark_return) }}</p>
        </div>
        <div class="rounded-2xl border border-slate-200 bg-white p-4">
          <p class="text-xs text-slate-400">最大回撤</p>
          <p class="mt-1.5 text-xl font-semibold text-red-600">{{ percent(backtest.metrics.max_drawdown) }}</p>
          <p class="mt-1 text-xs text-slate-400">年化 {{ percent(backtest.metrics.annualized_return) }}</p>
        </div>
        <div class="rounded-2xl border border-slate-200 bg-white p-4">
          <p class="text-xs text-slate-400">夏普 / 波动率</p>
          <p class="mt-1.5 text-xl font-semibold">{{ ratio(backtest.metrics.sharpe) }}</p>
          <p class="mt-1 text-xs text-slate-400">波动率 {{ percent(backtest.metrics.volatility) }} · {{ backtest.metrics.trade_count }} 笔交易</p>
        </div>
      </section>

      <div class="grid gap-4 xl:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)]">
        <UCard>
          <template #header>
            <div>
              <h3 class="text-sm font-semibold">净值曲线</h3>
              <p class="mt-0.5 text-xs text-slate-400">ECharts · 策略权益与等权基准（初始资金 {{ money(backtest.metrics.initial_cash) }}）</p>
            </div>
          </template>
          <EquityChart :points="backtest.equity" :initial-cash="backtest.metrics.initial_cash" />
        </UCard>

        <UCard>
          <template #header>
            <h3 class="text-sm font-semibold">策略配置</h3>
          </template>
          <dl class="grid grid-cols-2 gap-3 text-sm">
            <div>
              <dt class="text-xs text-slate-400">模板</dt>
              <dd class="mt-0.5 font-medium">{{ strategyTypeLabel(backtest.strategy.type) }}</dd>
            </div>
            <template v-if="(backtest.strategy.type ?? 'factor_rank') !== 'trend_following'">
              <div v-if="backtest.strategy.type === 'factor_blend'" class="col-span-2">
                <dt class="text-xs text-slate-400">等权合成因子</dt>
                <dd class="mt-0.5 break-words font-medium">{{ strategyDetail(backtest.strategy) }}</dd>
              </div>
              <template v-else>
                <div>
                  <dt class="text-xs text-slate-400">因子</dt>
                  <dd class="mt-0.5 font-medium">{{ backtest.strategy.factor }}</dd>
                </div>
                <div>
                  <dt class="text-xs text-slate-400">方向</dt>
                  <dd class="mt-0.5 font-medium">{{ directionLabel(backtest.strategy.direction ?? 'high') }}</dd>
                </div>
              </template>
              <div v-if="(backtest.strategy.type ?? 'factor_rank') === 'factor_threshold'">
                <dt class="text-xs text-slate-400">持仓范围</dt>
                <dd class="mt-0.5 font-medium">排名前 {{ backtest.strategy.percentile }}%，等权</dd>
              </div>
              <div v-else>
                <dt class="text-xs text-slate-400">持仓</dt>
                <dd class="mt-0.5 font-medium">前 {{ backtest.strategy.top_n }} 只，等权</dd>
              </div>
            </template>
            <template v-else>
              <div>
                <dt class="text-xs text-slate-400">短期均线</dt>
                <dd class="mt-0.5 font-medium">{{ backtest.strategy.short_window }} 日</dd>
              </div>
              <div>
                <dt class="text-xs text-slate-400">长期均线</dt>
                <dd class="mt-0.5 font-medium">{{ backtest.strategy.long_window }} 日</dd>
              </div>
              <div>
                <dt class="text-xs text-slate-400">持仓</dt>
                <dd class="mt-0.5 font-medium">前 {{ backtest.strategy.top_n }} 只，等权</dd>
              </div>
            </template>
            <div>
              <dt class="text-xs text-slate-400">调仓</dt>
              <dd class="mt-0.5 font-medium">每 {{ backtest.strategy.rebalance_days }} 个交易日</dd>
            </div>
            <div>
              <dt class="text-xs text-slate-400">单边成本</dt>
              <dd class="mt-0.5 font-medium">{{ backtest.strategy.cost_bps }} bp</dd>
            </div>
            <div>
              <dt class="text-xs text-slate-400">初始资金</dt>
              <dd class="mt-0.5 font-medium">{{ money(backtest.strategy.initial_cash) }}</dd>
            </div>
          </dl>
          <p v-if="rationale" class="mt-4 rounded-xl bg-slate-50 p-3 text-xs leading-5 text-slate-600">{{ rationale }}</p>
          <p class="mt-3 text-xs leading-5 text-slate-400">
            简化回测：收盘后按因子或均线信号排序，下一交易日开盘调仓，按 100 股整手成交并计入单边成本；未模拟涨跌停、停牌、申赎和真实撮合。
          </p>
        </UCard>
      </div>

      <UCard>
        <template #header>
          <div class="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
            <div>
              <h3 class="text-sm font-semibold">K 线复盘</h3>
              <p class="mt-0.5 text-xs text-slate-400">KLineChart · 日线与回测买卖点（买 / 卖标注）</p>
            </div>
            <div class="flex flex-wrap items-center gap-2 text-xs text-slate-500">
              <UInput
                v-if="(reviewData?.codes ?? initialCodes).length > 80"
                v-model="search"
                aria-label="查找股票代码"
                placeholder="搜索代码，显示前 80 只"
                size="sm"
              />
              <label for="review-code">标的</label>
              <select
                id="review-code"
                v-model="selectedCode"
                class="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm text-slate-700 outline-none focus:border-emerald-400"
              >
                <option v-for="code in availableCodes" :key="code" :value="code">{{ code }}</option>
              </select>
            </div>
          </div>
        </template>
        <div v-if="reviewPending" class="space-y-3">
          <USkeleton class="h-8 w-40" />
          <USkeleton class="h-[340px] w-full" />
        </div>
        <UAlert v-else-if="reviewError" color="error" variant="subtle" title="无法加载复盘数据" :description="reviewError">
          <template #actions>
            <UButton size="xs" color="error" variant="soft" label="重试" @click="review.refetch()" />
          </template>
        </UAlert>
        <template v-else-if="reviewData">
          <KlineReview :code="selectedCode" :bars="reviewData.bars" :trades="reviewData.trades" />
          <p class="mt-2 text-xs text-slate-400">
            {{ selectedCode }} · {{ reviewData.bars.length }} 根日线 · {{ reviewData.trades.length }} 个买卖点
          </p>
        </template>
      </UCard>

      <UCard :ui="{ body: 'p-0 sm:p-0' }">
        <template #header>
          <div class="flex items-center justify-between">
            <h3 class="text-sm font-semibold">逐笔成交</h3>
            <UBadge color="neutral" variant="subtle" :label="`${backtest.trades.length} 笔`" />
          </div>
        </template>
        <div v-if="!backtest.trades.length" class="px-5 py-10 text-center text-sm text-slate-400">
          本次策略没有产生成交。
        </div>
        <div v-else class="max-h-[420px] overflow-auto">
          <table class="w-full min-w-[760px] text-left text-sm">
            <thead class="sticky top-0 bg-slate-50 text-xs text-slate-500">
              <tr>
                <th class="px-5 py-3 font-medium">日期</th>
                <th class="px-5 py-3 font-medium">标的</th>
                <th class="px-5 py-3 font-medium">方向</th>
                <th class="px-5 py-3 font-medium">价格</th>
                <th class="px-5 py-3 font-medium">数量</th>
                <th class="px-5 py-3 font-medium">金额</th>
                <th class="px-5 py-3 font-medium">费用</th>
              </tr>
            </thead>
            <tbody class="divide-y divide-slate-100">
              <tr v-for="(trade, index) in backtest.trades" :key="index" class="hover:bg-slate-50/70">
                <td class="px-5 py-3 whitespace-nowrap">{{ trade.date }}</td>
                <td class="px-5 py-3 font-mono text-xs">{{ trade.code }}</td>
                <td class="px-5 py-3">
                  <UBadge
                    :color="trade.side === 'buy' ? 'success' : 'error'"
                    variant="subtle"
                    size="sm"
                    :label="trade.side === 'buy' ? '买入' : '卖出'"
                  />
                </td>
                <td class="px-5 py-3">{{ money(trade.price) }}</td>
                <td class="px-5 py-3">{{ trade.quantity }}</td>
                <td class="px-5 py-3">{{ money(trade.value) }}</td>
                <td class="px-5 py-3">{{ money(trade.fee) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </UCard>
    </template>
  </div>
</template>
