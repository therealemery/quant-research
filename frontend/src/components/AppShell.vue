<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { useWorkspaceStore } from '@/stores/workspace'
import SidebarContent from '@/components/SidebarContent.vue'

const route = useRoute()
const workspace = useWorkspaceStore()

const titles: Record<string, string> = {
  chat: '研究对话',
  backtests: '回测记录',
  backtest: '回测详情',
  factors: '因子库',
  settings: '模型与数据',
}
const title = computed(() => titles[String(route.name ?? 'chat')] ?? '研究工作台')
</script>

<template>
  <div class="min-h-screen bg-slate-50 text-slate-900">
    <aside class="fixed inset-y-0 left-0 z-40 hidden w-64 bg-slate-950 px-4 py-6 lg:block">
      <SidebarContent />
    </aside>

    <div v-if="workspace.sidebarOpen" class="fixed inset-0 z-50 lg:hidden">
      <button
        type="button"
        class="absolute inset-0 bg-slate-950/60"
        aria-label="关闭导航"
        @click="workspace.sidebarOpen = false"
      ></button>
      <aside class="absolute inset-y-0 left-0 w-72 bg-slate-950 px-4 py-6 shadow-2xl">
        <SidebarContent @navigate="workspace.sidebarOpen = false" />
      </aside>
    </div>

    <div class="lg:pl-64">
      <header class="sticky top-0 z-30 flex h-16 items-center justify-between border-b border-slate-200 bg-white/90 px-4 backdrop-blur sm:px-6 lg:px-8">
        <div class="flex items-center gap-3">
          <UButton
            class="lg:hidden"
            color="neutral"
            variant="ghost"
            icon="i-lucide-menu"
            aria-label="打开导航"
            @click="workspace.sidebarOpen = true"
          />
          <div>
            <p class="text-xs text-slate-400">研究工作台</p>
            <h1 class="text-base font-semibold">{{ title }}</h1>
          </div>
        </div>
        <div class="flex items-center gap-2">
          <UBadge class="hidden sm:inline-flex" color="success" variant="subtle" icon="i-lucide-shield-check" label="本地数据" />
          <UButton
            to="/settings"
            color="neutral"
            variant="outline"
            size="sm"
            icon="i-lucide-sliders-horizontal"
            label="设置"
          />
        </div>
      </header>

      <main class="mx-auto w-full max-w-[1500px] p-4 sm:p-6 lg:p-8">
        <RouterView />
      </main>
    </div>
  </div>
</template>
