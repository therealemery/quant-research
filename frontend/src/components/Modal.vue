<script setup>
import { nextTick, onBeforeUnmount, onMounted, ref } from 'vue'

defineEmits(['close'])

const dialog = ref(null)

onMounted(() => {
  nextTick(() => {
    if (dialog.value && !dialog.value.open) dialog.value.showModal()
  })
})

onBeforeUnmount(() => {
  if (dialog.value?.open) dialog.value.close()
})
</script>

<template>
  <dialog ref="dialog" @cancel.prevent="$emit('close')">
    <section id="content"><slot /></section>
  </dialog>
</template>
