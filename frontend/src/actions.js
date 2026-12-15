import { ref } from 'vue'

export const dialog = ref(null)

export function openNew(prefill = null) {
  dialog.value = { type: 'new', prefill }
}

export function openTrial(number) {
  dialog.value = { type: 'trial', number }
}

export function openRecover(family) {
  dialog.value = { type: 'recover', family }
}

export function closeDialog() {
  dialog.value = null
}

export function go(id) {
  if (window.location.hash !== `#${id}`) {
    window.location.hash = id
  }
}
