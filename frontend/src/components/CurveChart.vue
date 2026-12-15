<script setup>
import { nextTick, onMounted, ref, watch } from 'vue'

const props = defineProps({
  points: { type: Array, default: () => [] },
})

const plot = ref(null)

function draw() {
  if (!plot.value) return
  if (typeof window.drawCurve === 'function') {
    window.drawCurve(plot.value, props.points || [])
  } else {
    plot.value.textContent = '图表脚本未加载。'
  }
}

onMounted(() => nextTick(draw))
watch(() => props.points, () => nextTick(draw))
</script>

<template>
  <div ref="plot" class="plot"></div>
</template>
