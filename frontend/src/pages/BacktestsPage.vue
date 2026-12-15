<script setup lang="ts">
import { computed } from 'vue'
import { useBacktestsQuery } from '@/api/queries'
import { directionLabel, percent, ratio, shortTime } from '@/format'

const query = useBacktestsQuery()
const backtests = computed(() => query.data.value ?? [])
const pending = computed(() => query.isPending.value)
const errorMessage = computed(() => {
  const error = query.error.value
  return error ? (error instanceof Error ? error.message : '加载回测记录失败') : ''
})
</script>

<template>
  <div class="space-y-5">
    <div class="flex flex-col justify-between gap-3 md:flex-row md:items-end">
      <div>
        <p class="text-sm font-medium text-emerald-700">Backtests</p>
        <h2 class="mt-1 text-2xl font-semibold tracking-tight text-slate-900">回测记录</h2>
        <p class="mt-2 max-w-3xl text-sm leading-6 text-slate-500">
          每次流水线运行都会把策略与回测证据保存到 SQLite。回测结果不常变化，详情由 TanStack Query 缓存。
        </p>
      </div>
      <UBadge color="neutral" variant="subtle" :label="`${backtests.length} 条记录`" />
    </div>

    <UAlert v-if="errorMessage" color="error" variant="subtle" title="无法加载回测记录" :description="errorMessage">
      <template #actions>
        <UButton size="xs" color="error" variant="soft" label="重试" @click="query.refetch()" />
      </template>
    </UAlert>

    <UCard v-else :ui="{ body: 'p-0 sm:p-0' }">
      <div v-if="pending" class="space-y-3 p-5">
        <USkeleton class="h-10 w-full" />
        <USkeleton class="h-10 w-full" />
        <USkeleton class="h-10 w-full" />
      </div>

      <div v-else-if="!backtests.length" class="flex flex-col items-center justify-center gap-3 px-6 py-16 text-center">
        <span class="grid size-12 place-items-center rounded-2xl bg-slate-100 text-slate-500">
          <UIcon name="i-lucide-chart-column" class="size-6" />
        </span>
        <p class="text-sm text-slate-500">还没有回测记录。先到研究对话中提交一条自然语言需求。</p>
        <UButton to="/" icon="i-lucide-message-square-text" label="去研究对话" />
      </div>

      <div v-else class="overflow-x-auto">
        <table class="w-full min-w-[900px] text-left text-sm">
          <thead class="bg-slate-50 text-xs text-slate-500">
            <tr>
              <th class="px-5 py-3 font-medium">创建时间</th>
              <th class="px-5 py-3 font-medium">因子</th>
              <th class="px-5 py-3 font-medium">方向</th>
              <th class="px-5 py-3 font-medium">调仓</th>
              <th class="px-5 py-3 font-medium">总收益</th>
              <th class="px-5 py-3 font-medium">超额收益</th>
              <th class="px-5 py-3 font-medium">最大回撤</th>
              <th class="px-5 py-3 font-medium">夏普</th>
              <th class="px-5 py-3 font-medium">交易数</th>
              <th class="px-5 py-3 font-medium"></th>
            </tr>
          </thead>
          <tbody class="divide-y divide-slate-100">
            <tr v-for="item in backtests" :key="item.id" class="transition hover:bg-slate-50/70">
              <td class="px-5 py-3.5">
                <p>{{ shortTime(item.created_at) }}</p>
                <p class="mt-0.5 font-mono text-[11px] text-slate-400">{{ item.id }}</p>
              </td>
              <td class="px-5 py-3.5 font-medium">{{ item.strategy.factor }}</td>
              <td class="px-5 py-3.5">
                <UBadge
                  :color="item.strategy.direction === 'high' ? 'success' : 'warning'"
                  variant="subtle"
                  :label="directionLabel(item.strategy.direction)"
                />
              </td>
              <td class="px-5 py-3.5 whitespace-nowrap">{{ item.strategy.rebalance_days }} 日 / 前 {{ item.strategy.top_n }} 只</td>
              <td class="px-5 py-3.5 font-medium" :class="item.metrics.total_return >= 0 ? 'text-emerald-700' : 'text-red-600'">
                {{ percent(item.metrics.total_return) }}
              </td>
              <td class="px-5 py-3.5" :class="item.metrics.excess_return >= 0 ? 'text-emerald-700' : 'text-red-600'">
                {{ percent(item.metrics.excess_return) }}
              </td>
              <td class="px-5 py-3.5 text-red-600">{{ percent(item.metrics.max_drawdown) }}</td>
              <td class="px-5 py-3.5">{{ ratio(item.metrics.sharpe) }}</td>
              <td class="px-5 py-3.5">{{ item.metrics.trade_count }}</td>
              <td class="px-5 py-3.5 text-right">
                <UButton
                  :to="`/backtests/${item.id}`"
                  size="xs"
                  variant="soft"
                  color="neutral"
                  icon="i-lucide-arrow-up-right"
                  label="查看"
                />
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </UCard>
  </div>
</template>
