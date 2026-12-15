<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as echarts from 'echarts/core'
import { LineChart } from 'echarts/charts'
import { GridComponent, LegendComponent, TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import type { EChartsCoreOption } from 'echarts/core'
import type { EquityPoint } from '@/api/types'
import { money } from '@/format'

echarts.use([LineChart, GridComponent, LegendComponent, TooltipComponent, CanvasRenderer])

const props = defineProps<{ points: EquityPoint[]; initialCash: number }>()

const el = ref<HTMLDivElement | null>(null)
let chart: ReturnType<typeof echarts.init> | null = null
let observer: ResizeObserver | null = null

function option(): EChartsCoreOption {
  const dates = props.points.map((point) => point.date)
  const equity = props.points.map((point) => point.equity)
  const benchmark = props.points.map((point) => Number((point.benchmark * props.initialCash).toFixed(2)))
  return {
    animationDuration: 350,
    tooltip: {
      trigger: 'axis',
      valueFormatter: (value: unknown) => (typeof value === 'number' ? money(value) : String(value ?? '')),
    },
    legend: { data: ['策略权益', '等权基准'], top: 0, textStyle: { color: '#475569' } },
    grid: { left: 10, right: 16, top: 38, bottom: 8, containLabel: true },
    xAxis: {
      type: 'category',
      data: dates,
      boundaryGap: false,
      axisLabel: { color: '#94a3b8', fontSize: 11 },
      axisLine: { lineStyle: { color: '#cbd5e1' } },
    },
    yAxis: {
      type: 'value',
      scale: true,
      axisLabel: { color: '#94a3b8', fontSize: 11 },
      splitLine: { lineStyle: { color: '#e2e8f0' } },
    },
    series: [
      {
        name: '策略权益',
        type: 'line',
        data: equity,
        showSymbol: false,
        lineStyle: { width: 2, color: '#059669' },
        itemStyle: { color: '#059669' },
        areaStyle: { color: 'rgba(5, 150, 105, 0.08)' },
      },
      {
        name: '等权基准',
        type: 'line',
        data: benchmark,
        showSymbol: false,
        lineStyle: { width: 1.5, color: '#94a3b8', type: 'dashed' },
        itemStyle: { color: '#94a3b8' },
      },
    ],
  }
}

function render() {
  if (!el.value || !props.points.length) return
  if (!chart) chart = echarts.init(el.value)
  chart.setOption(option(), true)
}

onMounted(() => {
  render()
  observer = new ResizeObserver(() => chart?.resize())
  if (el.value) observer.observe(el.value)
})

watch(() => [props.points, props.initialCash], render, { deep: false })

onBeforeUnmount(() => {
  observer?.disconnect()
  chart?.dispose()
  chart = null
})
</script>

<template>
  <div ref="el" class="h-[320px] w-full"></div>
</template>
