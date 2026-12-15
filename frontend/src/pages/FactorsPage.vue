<script setup lang="ts">
import { computed, ref } from 'vue'
import ScopeSummary from '@/components/ScopeSummary.vue'
import { useFactorsQuery, useOverviewQuery } from '@/api/queries'
import { number, percent, ratio } from '@/format'
import FactorBarChart from '@/components/FactorBarChart.vue'

const overview = useOverviewQuery()
const data = computed(() => overview.data.value?.data)
const horizon = ref(5)
const options = [1, 5, 10, 20]
const query = useFactorsQuery(horizon)
const factors = computed(() => query.data.value?.factors ?? [])
const pending = computed(() => query.isPending.value)
const errorMessage = computed(() => {
  const error = query.error.value
  return error ? (error instanceof Error ? error.message : '加载因子评估失败') : ''
})
</script>

<template>
  <div class="space-y-5">
    <div class="flex flex-col justify-between gap-3 md:flex-row md:items-end">
      <div>
        <p class="text-sm font-medium text-emerald-700">Factor Lab</p>
        <h2 class="mt-1 text-2xl font-semibold tracking-tight text-slate-900">因子库</h2>
        <p class="mt-2 max-w-3xl text-sm leading-6 text-slate-500">
          按当前研究范围计算横截面 IC。选择预测期后查看每个因子的平均 IC、ICIR 与覆盖率。
        </p>
      </div>
      <div class="flex items-center gap-2">
        <span class="text-xs text-slate-400">预测期</span>
        <div class="flex rounded-xl border border-slate-200 bg-white p-1">
          <UButton
            v-for="value in options"
            :key="value"
            size="xs"
            :variant="horizon === value ? 'solid' : 'ghost'"
            :color="horizon === value ? 'primary' : 'neutral'"
            :label="`${value} 日`"
            @click="horizon = value"
          />
        </div>
      </div>
    </div>

    <div v-if="data" class="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3">
      <ScopeSummary :data="data" />
      <p v-if="data.source === 'quant-data' && !data.factor_names.includes('smart_money_q')" class="text-xs text-slate-500">
        查看聪明钱 Q 需指定 2 至 20 只有分钟行情的股票。
      </p>
    </div>

    <UAlert v-if="errorMessage" color="error" variant="subtle" title="无法加载因子评估" :description="errorMessage">
      <template #actions>
        <UButton size="xs" color="error" variant="soft" label="重试" @click="query.refetch()" />
      </template>
    </UAlert>

    <template v-else>
      <div class="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.15fr)]">
        <UCard>
          <template #header>
            <div class="flex items-center justify-between">
              <div>
                <h3 class="text-sm font-semibold">平均 IC 对比</h3>
                <p class="mt-0.5 text-xs text-slate-400">预测期 {{ horizon }} 个交易日 · 正值为正向、负值为反向</p>
              </div>
              <UBadge color="neutral" variant="subtle" :label="`${factors.length} 个因子`" />
            </div>
          </template>
          <div v-if="pending" class="space-y-3">
            <USkeleton class="h-6 w-1/2" />
            <USkeleton class="h-[220px] w-full" />
          </div>
          <FactorBarChart v-else-if="factors.length" :factors="factors" />
          <p v-else class="py-10 text-center text-sm text-slate-400">当前数据没有可用因子。</p>
        </UCard>

        <UCard>
          <template #header>
            <div>
              <h3 class="text-sm font-semibold">因子说明</h3>
              <p class="mt-0.5 text-xs text-slate-400">因子值缺失保持缺失；IC 只用于开发期筛选。</p>
            </div>
          </template>
          <div v-if="pending" class="space-y-3">
            <USkeleton class="h-12 w-full" />
            <USkeleton class="h-12 w-full" />
            <USkeleton class="h-12 w-full" />
          </div>
          <div v-else class="space-y-4">
            <div v-for="factor in factors" :key="factor.name" class="rounded-xl border border-slate-100 p-3">
              <div class="flex flex-wrap items-center gap-2">
                <span class="font-medium text-slate-800">{{ factor.label }}</span>
                <UBadge color="neutral" variant="subtle" size="sm" :label="factor.category" />
                <span class="font-mono text-[11px] text-slate-400">{{ factor.name }}</span>
              </div>
              <p class="mt-1.5 text-xs leading-5 text-slate-500">{{ factor.description }}</p>
              <div class="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-500">
                <span>IC {{ number(factor.mean_ic, 4) }}</span>
                <span>ICIR {{ ratio(factor.icir) }}</span>
                <span>正 IC 占比 {{ percent(factor.positive_ratio, 1) }}</span>
                <span>{{ factor.days }} 个交易日</span>
              </div>
            </div>
          </div>
        </UCard>
      </div>

      <UCard :ui="{ body: 'p-0 sm:p-0' }">
        <template #header>
          <h3 class="text-sm font-semibold">评估明细</h3>
        </template>
        <div v-if="pending" class="space-y-3 p-5">
          <USkeleton class="h-10 w-full" />
          <USkeleton class="h-10 w-full" />
        </div>
        <div v-else class="overflow-x-auto">
          <table class="w-full min-w-[760px] text-left text-sm">
            <thead class="bg-slate-50 text-xs text-slate-500">
              <tr>
                <th class="px-5 py-3 font-medium">因子</th>
                <th class="px-5 py-3 font-medium">类别</th>
                <th class="px-5 py-3 font-medium">平均 IC</th>
                <th class="px-5 py-3 font-medium">ICIR</th>
                <th class="px-5 py-3 font-medium">正 IC 占比</th>
                <th class="px-5 py-3 font-medium">有效交易日</th>
                <th class="px-5 py-3 font-medium">观测数</th>
              </tr>
            </thead>
            <tbody class="divide-y divide-slate-100">
              <tr v-for="factor in factors" :key="factor.name" class="hover:bg-slate-50/70">
                <td class="px-5 py-3.5">
                  <p class="font-medium">{{ factor.label }}</p>
                  <p class="font-mono text-[11px] text-slate-400">{{ factor.name }}</p>
                </td>
                <td class="px-5 py-3.5 text-slate-500">{{ factor.category }}</td>
                <td class="px-5 py-3.5 font-medium" :class="(factor.mean_ic ?? 0) >= 0 ? 'text-emerald-700' : 'text-red-600'">
                  {{ number(factor.mean_ic, 4) }}
                </td>
                <td class="px-5 py-3.5">{{ ratio(factor.icir) }}</td>
                <td class="px-5 py-3.5">{{ percent(factor.positive_ratio, 1) }}</td>
                <td class="px-5 py-3.5">{{ factor.days }}</td>
                <td class="px-5 py-3.5">{{ factor.observations }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </UCard>
    </template>
  </div>
</template>
