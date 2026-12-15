<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as echarts from 'echarts/core'
import { BarChart } from 'echarts/charts'
import { GridComponent, TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import type { EChartsCoreOption } from 'echarts/core'
import type { FactorEvaluation } from '@/api/types'
import { number } from '@/format'

echarts.use([BarChart, GridComponent, TooltipComponent, CanvasRenderer])

const props = defineProps<{ factors: FactorEvaluation[] }>()

const el = ref<HTMLDivElement | null>(null)
let chart: ReturnType<typeof echarts.init> | null = null
let observer: ResizeObserver | null = null

function option(): EChartsCoreOption {
  const sorted = [...props.factors].sort((a, b) => (b.mean_ic ?? 0) - (a.mean_ic ?? 0))
  return {
    animationDuration: 300,
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      valueFormatter: (value: unknown) => (typeof value === 'number' ? number(value, 4) : String(value ?? '')),
    },
    grid: { left: 10, right: 16, top: 20, bottom: 8, containLabel: true },
    xAxis: {
      type: 'category',
      data: sorted.map((factor) => factor.label),
      axisLabel: { color: '#64748b', fontSize: 11 },
      axisLine: { lineStyle: { color: '#cbd5e1' } },
    },
    yAxis: {
      type: 'value',
      axisLabel: { color: '#94a3b8', fontSize: 11 },
      splitLine: { lineStyle: { color: '#e2e8f0' } },
    },
    series: [{
      name: '平均 IC',
      type: 'bar',
      barMaxWidth: 42,
      data: sorted.map((factor) => ({
        value: factor.mean_ic ?? 0,
        itemStyle: { color: (factor.mean_ic ?? 0) >= 0 ? '#10b981' : '#ef4444', borderRadius: [4, 4, 0, 0] },
      })),
    }],
  }
}

function render() {
  if (!el.value || !props.factors.length) return
  if (!chart) chart = echarts.init(el.value)
  chart.setOption(option(), true)
}

onMounted(() => {
  render()
  observer = new ResizeObserver(() => chart?.resize())
  if (el.value) observer.observe(el.value)
})

watch(() => props.factors, render)

onBeforeUnmount(() => {
  observer?.disconnect()
  chart?.dispose()
  chart = null
})
</script>

<template>
  <div ref="el" class="h-[240px] w-full"></div>
</template>
