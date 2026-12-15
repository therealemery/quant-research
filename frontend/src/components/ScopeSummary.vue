<script setup lang="ts">
import type { DataOverview } from '@/api/types'
import { integer } from '@/format'

defineProps<{ data: DataOverview }>()
</script>

<template>
  <div class="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
    <div class="space-y-1">
      <div class="flex flex-wrap items-center gap-1.5 text-slate-700">
        <UBadge color="neutral" variant="subtle" :label="data.source_label || data.source" />
        <UBadge v-if="data.scope && data.scope.end >= '2025-01-01'" color="warning" variant="subtle" label="含保留样本" />
        <span>当前 {{ data.first_day }} 至 {{ data.last_day }}</span>
      </div>
      <p class="text-xs text-slate-500">
        {{ integer(data.symbols) }} 只 · {{ integer(data.days) }} 个交易日
        <template v-if="data.catalog">
          · 全库 {{ integer(data.catalog.symbols) }} 只，{{ data.catalog.first_day }} 至 {{ data.catalog.last_day }}
        </template>
      </p>
    </div>
    <UButton v-if="data.source === 'quant-data'" to="/settings" size="sm" variant="soft" label="调整范围" />
  </div>
</template>
