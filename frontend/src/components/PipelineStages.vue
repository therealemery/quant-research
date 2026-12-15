<script setup lang="ts">
import type { Stage } from '@/api/types'
import { pretty, shortTime, stageStatusColor } from '@/format'

defineProps<{ stages: Stage[] }>()

const labels: Record<string, string> = {
  pending: '等待', running: '进行中', succeeded: '完成', failed: '失败',
}

function circleClass(status: string): string {
  if (status === 'succeeded') return 'border-emerald-200 bg-emerald-50 text-emerald-700'
  if (status === 'failed') return 'border-red-200 bg-red-50 text-red-700'
  if (status === 'running') return 'border-sky-200 bg-sky-50 text-sky-700'
  return 'border-slate-200 bg-white text-slate-400'
}
</script>

<template>
  <ol class="space-y-2">
    <li v-for="(stage, index) in stages" :key="stage.key" class="flex gap-3">
      <div class="flex flex-col items-center">
        <span class="grid size-7 shrink-0 place-items-center rounded-full border text-xs" :class="circleClass(stage.status)">
          <UIcon v-if="stage.status === 'succeeded'" name="i-lucide-check" class="size-4" />
          <UIcon v-else-if="stage.status === 'failed'" name="i-lucide-x" class="size-4" />
          <UIcon v-else-if="stage.status === 'running'" name="i-lucide-loader-circle" class="size-4 animate-spin" />
          <span v-else>{{ index + 1 }}</span>
        </span>
        <span v-if="index < stages.length - 1" class="mt-1 w-px flex-1 bg-slate-200"></span>
      </div>
      <div class="min-w-0 flex-1 pb-3">
        <div class="flex flex-wrap items-center gap-2">
          <span class="text-sm font-medium text-slate-800">{{ stage.title }}</span>
          <UBadge :color="stageStatusColor(stage.status)" variant="subtle" size="sm" :label="labels[stage.status] ?? stage.status" />
        </div>
        <p v-if="stage.summary" class="mt-1 whitespace-pre-wrap text-sm leading-6 text-slate-600">{{ stage.summary }}</p>
        <p v-if="stage.error" class="mt-1 text-sm text-red-600">{{ stage.error }}</p>
        <details v-if="stage.details" class="mt-2 text-xs">
          <summary class="cursor-pointer select-none font-medium text-emerald-700">查看阶段产物</summary>
          <pre class="mt-2 max-h-72 overflow-auto rounded-lg bg-slate-950 p-3 text-[11px] leading-5 text-slate-200">{{ pretty(stage.details) }}</pre>
        </details>
        <p v-if="stage.started_at" class="mt-1 text-[11px] text-slate-400">
          {{ shortTime(stage.started_at) }} → {{ stage.finished_at ? shortTime(stage.finished_at) : '进行中' }}
        </p>
      </div>
    </li>
  </ol>
</template>
