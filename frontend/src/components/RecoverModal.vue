<script setup>
import { ref } from 'vue'
import { deskAction } from '../store'
import { closeDialog } from '../actions'
import { notify } from '../ui'
import Modal from './Modal.vue'

const props = defineProps({
  family: { type: String, required: true },
})

const reason = ref('')
const error = ref('')
const busy = ref(false)

async function submit() {
  error.value = ''
  const text = reason.value.trim()
  if (!text) {
    error.value = '请填写恢复原因。'
    return
  }
  if (text.length > 500) {
    error.value = '恢复原因不能超过 500 字。'
    return
  }
  busy.value = true
  try {
    await deskAction('recover', { family: props.family, reason: text })
    closeDialog()
    notify(`研究族 ${props.family} 的中断试验已关闭，恢复原因已记录。`)
  } catch (problem) {
    error.value = problem.message
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <Modal @close="closeDialog">
    <div class="row">
      <div>
        <h2>恢复中断试验</h2>
        <p>研究族 {{ family }}</p>
      </div>
      <button class="close" type="button" aria-label="关闭" @click="closeDialog">×</button>
    </div>

    <div class="notice">
      恢复会关闭遗留的 RUNNING 试验并记录原因，该次试验仍计入预算。仅在确认工作进程已经退出后使用。
    </div>

    <form @submit.prevent="submit">
      <label>
        恢复原因
        <textarea
          v-model="reason"
          rows="3"
          maxlength="500"
          placeholder="例如：工作进程已退出，确认未完成。"
        ></textarea>
      </label>
      <p v-if="error" class="error-text" role="alert">{{ error }}</p>
      <div class="tools">
        <button type="button" @click="closeDialog">取消</button>
        <button class="primary" type="submit" :disabled="busy || !reason.trim()">
          {{ busy ? '恢复中…' : '确认恢复' }}
        </button>
      </div>
    </form>
  </Modal>
</template>
