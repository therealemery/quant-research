<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { useOverviewQuery } from '@/api/queries'

defineEmits<{ navigate: [] }>()

const route = useRoute()
const overview = useOverviewQuery()
const overviewData = computed(() => overview.data.value)
const model = computed(() => overviewData.value?.model)
const data = computed(() => overviewData.value?.data)

const items = [
  { to: '/', label: '研究对话', icon: 'i-lucide-message-square-text', match: (path: string) => path === '/' },
  { to: '/backtests', label: '回测记录', icon: 'i-lucide-chart-column', match: (path: string) => path.startsWith('/backtests') },
  { to: '/factors', label: '因子库', icon: 'i-lucide-flask-conical', match: (path: string) => path.startsWith('/factors') },
  { to: '/settings', label: '模型与数据', icon: 'i-lucide-settings-2', match: (path: string) => path.startsWith('/settings') },
]
</script>

<template>
  <div class="flex h-full flex-col">
    <RouterLink to="/" class="flex items-center gap-3 px-2" @click="$emit('navigate')">
      <span class="grid size-10 place-items-center rounded-xl bg-emerald-400/15 text-emerald-300">
        <UIcon name="i-lucide-line-chart" class="size-6" />
      </span>
      <span>
        <span class="block text-base font-semibold text-white">Quant Research</span>
        <span class="block text-xs text-slate-400">量化研究工作台</span>
      </span>
    </RouterLink>

    <nav class="mt-8 flex flex-1 flex-col gap-1" aria-label="主导航">
      <RouterLink
        v-for="item in items"
        :key="item.to"
        :to="item.to"
        class="flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm transition"
        :class="item.match(route.path)
          ? 'bg-emerald-400/15 font-medium text-emerald-300'
          : 'text-slate-300 hover:bg-white/5 hover:text-white'"
        @click="$emit('navigate')"
      >
        <UIcon :name="item.icon" class="size-5" />
        <span>{{ item.label }}</span>
      </RouterLink>
    </nav>

    <div class="mt-auto space-y-3 rounded-2xl border border-white/10 bg-white/5 p-4 text-xs text-slate-400">
      <div class="flex items-center justify-between gap-2">
        <span>模型</span>
        <UBadge
          :color="model?.configured ? 'success' : 'neutral'"
          variant="subtle"
          :label="model?.verified ? 'LLM 已验证' : model?.configured ? 'LLM 已配置' : '内置规则'"
        />
      </div>
      <div class="flex items-center justify-between gap-2">
        <span>数据</span>
        <span class="truncate text-slate-300">{{ data?.source_label || '加载中…' }}</span>
      </div>
      <p v-if="model?.configured" class="truncate">当前模型：{{ model.model }}</p>
      <p v-else class="leading-5">
        在“模型与数据”中配置兼容接口，启用模型问答。
      </p>
    </div>
  </div>
</template>
