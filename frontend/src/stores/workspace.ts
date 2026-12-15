import { defineStore } from 'pinia'
import { ref } from 'vue'

export const useWorkspaceStore = defineStore('workspace', () => {
  const selectedRunId = ref<string | null>(null)
  const draft = ref('')
  const sidebarOpen = ref(false)

  function selectRun(id: string | null) {
    selectedRunId.value = id
  }

  return { selectedRunId, draft, sidebarOpen, selectRun }
})
