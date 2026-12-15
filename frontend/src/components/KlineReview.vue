<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { dispose, init, type Chart, type KLineData } from 'klinecharts'
import type { Bar, Trade } from '@/api/types'

const props = defineProps<{ code: string; bars: Bar[]; trades: Trade[] }>()

const el = ref<HTMLDivElement | null>(null)
let chart: Chart | null = null
let observer: ResizeObserver | null = null
let overlayTimer: number | null = null

function timestamp(day: string): number {
  return Date.parse(`${day}T00:00:00+08:00`)
}

function series(): KLineData[] {
  return props.bars.map((bar) => ({
    timestamp: timestamp(bar.day),
    open: bar.open,
    high: bar.high,
    low: bar.low,
    close: bar.close,
    volume: bar.volume,
  }))
}

function mount() {
  if (!el.value || !props.bars.length) return
  if (chart) {
    dispose(chart)
    chart = null
  }
  if (overlayTimer !== null) {
    window.clearTimeout(overlayTimer)
    overlayTimer = null
  }
  const current = init(el.value, { locale: 'zh-CN', timezone: 'Asia/Shanghai', styles: 'light' })
  if (!current) return
  chart = current
  const data = series()
  current.setDataLoader({
    getBars: ({ callback }) => {
      callback(data, false)
    },
  })
  current.setSymbol({ ticker: props.code, pricePrecision: 2, volumePrecision: 0 })
  current.setPeriod({ type: 'day', span: 1 })
  overlayTimer = window.setTimeout(() => {
    if (!chart) return
    for (const trade of props.trades) {
      chart.createOverlay({
        name: 'simpleAnnotation',
        points: [{ timestamp: timestamp(trade.date), value: trade.price }],
        extendData: trade.side === 'buy' ? '买' : '卖',
      })
    }
    chart.scrollToRealTime(0)
    overlayTimer = null
  }, 80)
}

onMounted(() => {
  void nextTick(mount)
  observer = new ResizeObserver(() => chart?.resize())
  if (el.value) observer.observe(el.value)
})

watch(() => [props.code, props.bars, props.trades], () => {
  void nextTick(mount)
})

onBeforeUnmount(() => {
  observer?.disconnect()
  if (overlayTimer !== null) window.clearTimeout(overlayTimer)
  if (chart) {
    dispose(chart)
    chart = null
  }
})
</script>

<template>
  <div>
    <div v-show="bars.length" ref="el" class="h-[360px] w-full"></div>
    <div v-if="!bars.length" class="flex h-[240px] items-center justify-center text-sm text-slate-400">
      当前区间没有可展示的日线数据。
    </div>
  </div>
</template>
