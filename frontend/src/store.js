import { reactive } from 'vue'
import { request } from './api'

export const store = reactive({
  state: null,
  loading: false,
  error: '',

  async load() {
    this.loading = true
    try {
      this.state = await request('state')
      this.error = ''
    } catch (error) {
      this.error = error.message
      throw error
    } finally {
      this.loading = false
    }
  },
})

export async function deskAction(kind, payload) {
  const result = await request(kind, payload)
  try {
    await store.load()
  } catch {
    // The view keeps the error banner from store.error; the action itself succeeded.
  }
  return result
}
