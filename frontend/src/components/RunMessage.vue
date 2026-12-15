<script setup lang="ts">
import type { Run } from '@/api/types'
import { dataSource, percent, ratio, runStatusColor, runStatusLabel, shortTime } from '@/format'

defineProps<{ run: Run }>()
defineEmits<{ select: [id: string] }>()

function chipClass(status: string): string {
  if (status === 'succeeded') return 'bg-emerald-50 text-emerald-700'
  if (status === 'failed') return 'bg-red-50 text-red-600'
  if (status === 'running') return 'bg-sky-50 text-sky-700'
  return 'bg-slate-100 text-slate-400'
}
</script>

<template>
  <div class="space-y-2">
    <div class="flex justify-end">
      <div class="max-w-[88%] whitespace-pre-wrap rounded-2xl rounded-br-md bg-emerald-600 px-4 py-2.5 text-sm leading-6 text-white shadow-sm">
        {{ run.prompt }}
      </div>
    </div>
    <div class="flex items-start gap-2.5">
      <div class="grid size-8 shrink-0 place-items-center rounded-full bg-slate-900 text-white">
        <UIcon name="i-lucide-bot" class="size-4" />
      </div>
      <div class="min-w-0 flex-1 rounded-2xl rounded-tl-md border border-slate-200 bg-white p-3 shadow-sm">
        <div class="flex flex-wrap items-center gap-2">
          <UBadge :color="runStatusColor(run.status)" variant="subtle" size="sm" :label="runStatusLabel(run.status)" />
          <UBadge color="neutral" variant="subtle" size="sm" :label="run.result?.kind === 't0' ? 'T+0 · 合成数据' : run.mode === 'llm' ? 'LLM' : '内置规则'" />
          <UBadge
            v-if="run.result?.kind === 'clarify'"
            color="warning"
            variant="subtle"
            size="sm"
            label="需要补充"
          />
          <span class="text-[11px] text-slate-400">{{ shortTime(run.created_at) }}</span>
        </div>

        <div v-if="run.stages.some(stage => ['factor', 'backtest', 't0'].includes(stage.key))" class="mt-2 flex flex-wrap gap-1.5">
          <span
            v-for="stage in run.stages"
            :key="stage.key"
            class="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px]"
            :class="chipClass(stage.status)"
          >
            {{ stage.status === 'running' ? '◌' : stage.status === 'succeeded' ? '✓' : stage.status === 'failed' ? '✕' : '·' }}
            {{ stage.title }}
          </span>
        </div>

        <p v-if="run.status === 'running' || run.status === 'queued'" class="mt-3 text-sm text-slate-500">
          正在处理…
        </p>
        <p v-else-if="run.error" class="mt-3 text-sm text-red-600">{{ run.error }}</p>
        <template v-else-if="run.result">
          <p class="mt-3 whitespace-pre-wrap break-words text-sm leading-6 text-slate-700" :class="{ 'line-clamp-4': run.result.backtest_id }">{{ run.result.answer }}</p>
          <details v-if="run.result.kind === 't0' && run.result.study" class="mt-3 text-xs text-slate-600">
            <summary class="cursor-pointer font-medium text-emerald-700">查看合成 T+0 演练明细</summary>
            <pre class="mt-2 max-h-80 overflow-auto rounded-lg bg-slate-50 p-3">{{ JSON.stringify(run.result.study, null, 2) }}</pre>
          </details>
          <template v-else-if="run.result.metrics && run.result.backtest_id">
            <div class="mt-3 flex flex-wrap items-center gap-3 text-xs text-slate-500">
              <span>{{ dataSource(run.result.metrics) }} · {{ run.result.metrics.start }} 至 {{ run.result.metrics.end }}</span>
              <span class="font-medium text-slate-900">{{ percent(run.result.metrics.total_return) }}</span>
              <span>回撤 {{ percent(run.result.metrics.max_drawdown) }}</span>
              <span>夏普 {{ ratio(run.result.metrics.sharpe) }}</span>
            </div>
            <div class="mt-3 flex flex-wrap gap-2">
              <UButton
                size="xs"
                variant="soft"
                color="neutral"
                icon="i-lucide-list-tree"
                label="查看研究详情"
                @click="$emit('select', run.id)"
              />
              <UButton
                size="xs"
                variant="soft"
                color="primary"
                icon="i-lucide-chart-column"
                label="回测详情"
                :to="`/backtests/${run.result.backtest_id}`"
              />
            </div>
          </template>
          <div v-else-if="run.result.kind === 'factor'" class="mt-3">
            <UButton
              size="xs"
              variant="soft"
              color="neutral"
              icon="i-lucide-list-tree"
              label="查看因子评估"
              @click="$emit('select', run.id)"
            />
          </div>
        </template>
      </div>
    </div>
  </div>
</template>
