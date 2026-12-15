<script setup lang="ts">
import { computed, reactive, watch } from 'vue'
import { useToast } from '@nuxt/ui/composables'
import type { DataCatalog, DataOverview, ResearchScope } from '@/api/types'
import { useUpdateScope } from '@/api/queries'
import { integer } from '@/format'

const props = defineProps<{ data: DataOverview; catalog: DataCatalog; scope: ResearchScope }>()
const toast = useToast()
const update = useUpdateScope()
const pending = computed(() => update.isPending.value)
const draft = reactive({ start: '', end: '', codes: '' })
const codes = computed(() => [...new Set(draft.codes.toUpperCase().split(/[，,、;；\s]+/).filter(Boolean))])

function reset() {
  draft.start = props.scope.start
  draft.end = props.scope.end
  draft.codes = props.scope.codes.join(', ')
  update.reset()
}

watch(() => JSON.stringify(props.scope), reset, { immediate: true })

async function apply() {
  if (pending.value || !draft.start || !draft.end || draft.start > draft.end) return
  try {
    const data = await update.mutateAsync({ start: draft.start, end: draft.end, codes: codes.value })
    toast.add({
      title: '研究范围已更新',
      description: data.first_day + ' 至 ' + data.last_day + ' · ' + integer(data.symbols) + ' 只标的',
      color: 'success',
    })
  } catch {
    // Keep the draft for correction. The error is shown next to the form.
  }
}
</script>

<template>
  <UCard>
    <template #header>
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-2">
          <h3 class="font-semibold">股票行情</h3>
          <UBadge color="success" variant="subtle" label="quant-data · 只读" />
        </div>
        <span class="text-xs text-slate-500">研究范围用于后续日线回测和因子评估</span>
      </div>
    </template>
    <div class="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.15fr)]">
      <div class="space-y-3">
        <h4 class="text-sm font-semibold text-slate-700">全库覆盖</h4>
        <div class="grid gap-3 sm:grid-cols-2">
          <div class="rounded-xl bg-slate-50 p-3">
            <div class="text-xs text-slate-500">股票日线 · {{ integer(catalog.symbols) }} 只</div>
            <p class="mt-2 text-lg font-semibold tabular-nums">{{ integer(catalog.daily_bars) }} <span class="text-xs font-normal">条</span></p>
            <div class="mt-1 text-xs leading-5 text-slate-500">
              {{ catalog.first_day }} 至 {{ catalog.last_day }}<br>{{ integer(catalog.days) }} 个交易日
            </div>
          </div>
          <div class="rounded-xl bg-slate-50 p-3">
            <div class="text-xs text-slate-500">股票 1 分钟线</div>
            <p class="mt-2 text-lg font-semibold tabular-nums">{{ integer(catalog.minute_bars) }} <span class="text-xs font-normal">条</span></p>
            <div class="mt-1 text-xs leading-5 text-slate-500">
              {{ catalog.minute_first_day || '—' }} 至 {{ catalog.minute_last_day || '—' }}<br>{{ integer(catalog.partitions) }} 个月度分区
            </div>
          </div>
        </div>
        <p class="text-xs leading-5 text-slate-500">
          日线因子采用复权收盘价。回测按原始价格撮合，未计除权分红。底仓 T+0 演练仍使用合成样本。
        </p>
        <details v-if="catalog.files?.length" class="text-xs text-slate-600">
          <summary class="cursor-pointer font-medium text-emerald-700">查看 quant-data/clean 数据目录（{{ catalog.files.length }} 项）</summary>
          <p class="my-2 leading-5">此处仅列出库存，工作台目前使用股票日线和 1 分钟线。</p>
          <div class="max-h-52 overflow-auto">
            <table class="w-full text-left">
              <thead class="sticky top-0 bg-white text-slate-500">
                <tr><th>数据集</th><th class="text-right">文件数</th><th class="text-right">大小（MiB）</th></tr>
              </thead>
              <tbody class="divide-y divide-slate-100">
                <tr v-for="item in catalog.files" :key="item.name">
                  <td class="break-all py-1 font-mono">{{ item.name }}</td>
                  <td class="text-right">{{ integer(item.files) }}</td>
                  <td class="text-right">{{ integer(item.bytes / 1048576) }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </details>
      </div>
      <form class="space-y-3" @submit.prevent="apply">
        <div>
          <h4 class="text-sm font-semibold text-slate-700">当前研究范围</h4>
          <p class="mt-1 text-xs leading-5 text-emerald-700" aria-live="polite">
            {{ data.first_day }} 至 {{ data.last_day }} · {{ integer(data.symbols) }} 只 · {{ integer(data.days) }} 个交易日 · {{ integer(data.daily_bars) }} 条日线
          </p>
        </div>
        <div class="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <UFormField label="开始日期" name="start" required>
            <UInput v-model="draft.start" type="date" class="w-full" :min="catalog.first_day" :max="catalog.last_day" :disabled="pending" required />
          </UFormField>
          <UFormField label="结束日期" name="end" required>
            <UInput v-model="draft.end" type="date" class="w-full" :min="draft.start || catalog.first_day" :max="catalog.last_day" :disabled="pending" required />
          </UFormField>
        </div>
        <UAlert
          v-if="draft.end >= '2025-01-01' || scope.end >= '2025-01-01'"
          color="warning"
          variant="subtle"
          icon="i-lucide-triangle-alert"
          :title="scope.end >= '2025-01-01' ? '当前范围包含保留样本' : '应用后将使用 2025 年起的保留样本'"
          description="该区间用于样本外验证，建议开发调参时将结束日期设在 2024 年内。"
        />
        <UFormField label="股票代码" name="codes" :hint="codes.length ? '已选 ' + integer(codes.length) + ' 只' : '留空选择全部'">
          <UTextarea v-model="draft.codes" class="w-full" :rows="2" placeholder="例如 600000.SH, 000001.SZ" :disabled="pending" spellcheck="false" />
        </UFormField>
        <p class="text-xs leading-5 text-slate-500">
          支持六位代码，可加交易所后缀。用逗号、空格或换行分隔。单次最多 40 万条日线。计算聪明钱 Q 需指定 2 至 20 只有分钟行情的股票，含预热期最多 2.5 万个标的日。
        </p>
        <UAlert v-if="update.error.value" color="error" variant="subtle" title="研究范围未更新" :description="update.error.value.message" />
        <div class="flex flex-wrap gap-2">
          <UButton type="submit" :loading="pending" :label="pending ? '正在更新…' : '应用研究范围'" />
          <UButton type="button" color="neutral" variant="outline" :disabled="pending" label="恢复当前设置" @click="reset" />
          <UButton to="/factors" variant="ghost" :disabled="pending" label="查看因子库" />
        </div>
      </form>
    </div>
  </UCard>
</template>
