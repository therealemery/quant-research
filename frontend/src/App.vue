<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { store } from './store'
import { dialog, openNew } from './actions'
import { notify, toast } from './ui'
import Overview from './components/Overview.vue'
import Plans from './components/Plans.vue'
import Trials from './components/Trials.vue'
import FactorView from './components/FactorView.vue'
import AssistantView from './components/AssistantView.vue'
import NewResearchModal from './components/NewResearchModal.vue'
import TrialDetail from './components/TrialDetail.vue'
import RecoverModal from './components/RecoverModal.vue'

const ROUTES = [
  {
    id: 'overview', label: '总览', title: '研究总览', group: 'main',
    icon: 'M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z',
  },
  {
    id: 'plans', label: '研究计划', title: '研究计划', group: 'main',
    icon: 'M7 3h8l4 4v14H7zM15 3v4h4M10 12h6M10 16h6',
  },
  {
    id: 'trials', label: '全部试验', title: '全部试验', group: 'main',
    icon: 'M4 19h16M6 15l4-5 3 3 5-7',
  },
  {
    id: 'factor', label: '因子快照', title: '因子快照', group: 'data',
    icon: 'M4 6c0-1.7 3.6-3 8-3s8 1.3 8 3-3.6 3-8 3-8-1.3-8-3zM4 6v6c0 1.7 3.6 3 8 3s8-1.3 8-3V6M4 12v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6',
  },
  {
    id: 'assistant', label: '模型助手', title: '模型助手', group: 'data',
    icon: 'M12 3l1.9 4.8L19 9.7l-4.7 1.9L12 17l-1.9-5.4L5 9.7l5.1-1.9zM19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8z',
  },
]

const VIEWS = {
  overview: Overview,
  plans: Plans,
  trials: Trials,
  factor: FactorView,
  assistant: AssistantView,
}

function readRoute() {
  const id = window.location.hash.replace(/^#\/?/, '')
  return ROUTES.some((item) => item.id === id) ? id : 'overview'
}

const route = ref(readRoute())
const page = computed(() => ROUTES.find((item) => item.id === route.value) || ROUTES[0])
const view = computed(() => VIEWS[route.value])
const mainNav = ROUTES.filter((item) => item.group === 'main')
const dataNav = ROUTES.filter((item) => item.group === 'data')

function syncRoute() {
  route.value = readRoute()
}

async function loadState() {
  try {
    await store.load()
  } catch {
    // The error banner in the page shows the message.
  }
}

async function refresh() {
  try {
    await store.load()
    notify('账本已刷新。')
  } catch (error) {
    notify(error.message)
  }
}

onMounted(() => {
  window.addEventListener('hashchange', syncRoute)
  if (window.location.hash !== `#${readRoute()}`) {
    history.replaceState(null, '', `#${readRoute()}`)
  }
  route.value = readRoute()
  loadState()
})

onBeforeUnmount(() => {
  window.removeEventListener('hashchange', syncRoute)
})
</script>

<template>
  <aside>
    <a class="brand" href="#overview">
      <svg width="33" height="33" viewBox="0 0 36 36" fill="none" stroke="currentColor" stroke-width="4" aria-hidden="true">
        <circle cx="16" cy="16" r="13"/>
        <path d="M8 20l6-7 5 5 6-8m-4 12 12 12"/>
      </svg>
      Quant Research
    </a>
    <nav aria-label="主导航">
      <label>工作区</label>
      <a
        v-for="item in mainNav"
        :key="item.id"
        :href="'#' + item.id"
        :class="{ on: route === item.id }"
        :aria-current="route === item.id ? 'page' : undefined"
      >
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path :d="item.icon"/>
        </svg>
        <span>{{ item.label }}</span>
      </a>
      <label>数据与模型</label>
      <a
        v-for="item in dataNav"
        :key="item.id"
        :href="'#' + item.id"
        :class="{ on: route === item.id }"
        :aria-current="route === item.id ? 'page' : undefined"
      >
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path :d="item.icon"/>
        </svg>
        <span>{{ item.label }}</span>
      </a>
    </nav>
    <div class="foot"><span class="light"></span> 本地工作区 <small>V1.1</small></div>
  </aside>

  <main>
    <header>
      <div id="path">研究工作区 <b>{{ page.title }}</b></div>
      <div class="line">
        <button
          data-act="refresh"
          id="refresh"
          type="button"
          aria-label="刷新账本"
          title="刷新账本"
          :disabled="store.loading"
          @click="refresh"
        >
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="M20 11a8 8 0 1 0-2.3 6.3M20 5v6h-6"/>
          </svg>
        </button>
        <button class="primary" type="button" @click="openNew()">
          ＋ 新建研究
        </button>
      </div>
    </header>

    <article id="page" aria-live="polite">
      <div v-if="store.error" class="notice error">
        {{ store.error }}
        <button class="link" type="button" @click="refresh">重试</button>
      </div>
      <div v-if="!store.state && store.loading" class="boot">正在加载本地账本…</div>
      <component :is="view" v-else-if="store.state" />
      <div v-else-if="!store.error" class="boot">正在加载本地账本…</div>
    </article>
  </main>

  <NewResearchModal v-if="dialog?.type === 'new'" :prefill="dialog.prefill ?? null" />
  <TrialDetail v-if="dialog?.type === 'trial'" :number="dialog.number" />
  <RecoverModal v-if="dialog?.type === 'recover'" :family="dialog.family" />

  <div role="status" id="toast" :hidden="!toast">{{ toast }}</div>
</template>
