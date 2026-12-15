import './assets/main.css'

import { createApp } from 'vue'
import { createPinia } from 'pinia'
import { VueQueryPlugin } from '@tanstack/vue-query'
import ui from '@nuxt/ui/vue-plugin'

import App from './App.vue'
import router from './router'
import { queryClient } from './api/queryClient'

const app = createApp(App)
app.use(createPinia())
app.use(router)
app.use(ui)
app.use(VueQueryPlugin, { queryClient })
app.mount('#app')
