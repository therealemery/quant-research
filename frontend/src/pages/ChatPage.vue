<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useQueryClient } from '@tanstack/vue-query'
import { useToast } from '@nuxt/ui/composables'
import { useOverviewQuery, useRunQuery, useRunsQuery, useStartRunMutation } from '@/api/queries'
import { useWorkspaceStore } from '@/stores/workspace'
import RunMessage from '@/components/RunMessage.vue'
import RunInspector from '@/components/RunInspector.vue'

const workspace = useWorkspaceStore()
const toast = useToast()
const client = useQueryClient()
const overview = useOverviewQuery()
const overviewData = computed(() => overview.data.value)
const outdated = computed(() => overviewData.value && (!overviewData.value.conversation_routing || overviewData.value.model.verified === undefined))
const canSend = computed(() => overviewData.value?.conversation_routing === true && !outdated.value && !overview.isError.value)
const runsQuery = useRunsQuery()
const runs = computed(() => [...(runsQuery.data.value ?? [])].reverse())
const runsPending = computed(() => runsQuery.isPending.value)
const runsError = computed(() => {
  const error = runsQuery.error.value
  return error ? (error instanceof Error ? error.message : '加载研究记录失败') : ''
})
const startRun = useStartRunMutation()
const starting = computed(() => startRun.isPending.value)
const selectedRunId = computed(() => workspace.selectedRunId)
const selectedRun = useRunQuery(selectedRunId)

const showDetails = computed(() => selectedRun.data.value?.stages.some(stage =>
  ['factor', 'strategy', 'backtest', 'report'].includes(stage.key),
))
const messageList = ref<HTMLElement>()
watch(() => {
  const last = runs.value.at(-1)
  return last && last.id + last.status
}, () => {
  const list = messageList.value
  if (list) list.scrollTop = list.scrollHeight
}, { flush: 'post' })

const examples = [
  { label: '如何开始？', prompt: '如何开始？' },
  { label: '回测 5 日反转', prompt: '回测 5 日反转因子，每 5 个交易日调仓。' },
  { label: '评估动量 IC', prompt: '只评估 10 日动量因子的 IC。' },
  { label: '多因子等权', prompt: '回测 10 日动量和 5 日反转等权组合，持有前 3 只' },
  { label: '合成 T+0', prompt: '运行合成底仓 T+0，阈值 100 bp' },
  { label: '双均线回测', prompt: '回测 5 日和 20 日双均线趋势策略。' },
  { label: '换策略', prompt: '我想测试其他的策略，有什么可选？' },
]

watch(() => runsQuery.data.value, (list) => {
  if (!list?.length) {
    if (workspace.selectedRunId && !list) workspace.selectRun(null)
    return
  }
  if (!workspace.selectedRunId || !list.some((run) => run.id === workspace.selectedRunId)) {
    workspace.selectRun(list[0]!.id)
  }
}, { immediate: true })

watch(() => selectedRun.data.value?.status, (status, previous) => {
  if (!status || status === previous) return
  if (status === 'succeeded' || status === 'failed') {
    void client.invalidateQueries({ queryKey: ['runs'] })
    void client.invalidateQueries({ queryKey: ['overview'] })
    if (status === 'succeeded') void client.invalidateQueries({ queryKey: ['backtests'] })
  }
})

async function submit() {
  const text = workspace.draft.trim()
  if (!text || starting.value || !canSend.value) return
  try {
    const run = await startRun.mutateAsync(text)
    workspace.draft = ''
    workspace.selectRun(run.id)
  } catch (error) {
    toast.add({
      title: '消息发送失败',
      description: error instanceof Error ? error.message : '请检查后端服务和输入内容。',
      color: 'error',
    })
  }
}

function onKeydown(event: KeyboardEvent) {
  if ((event.metaKey || event.ctrlKey) && event.key === 'Enter') {
    event.preventDefault()
    void submit()
  }
}

function onFinished() {
  void client.invalidateQueries({ queryKey: ['runs'] })
  void client.invalidateQueries({ queryKey: ['backtests'] })
  void client.invalidateQueries({ queryKey: ['overview'] })
}
</script>

<template>
  <div class="space-y-5">
    <div class="flex flex-col justify-between gap-3 md:flex-row md:items-end">
      <div>
        <h2 class="mt-1 text-2xl font-semibold tracking-tight text-slate-900">研究对话</h2>
        <p class="mt-2 max-w-3xl text-sm leading-6 text-slate-500">
          可以直接提问、单独评估因子，或指定策略进行回测。底仓 T+0 使用独立合成样本。
        </p>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <UBadge
          v-if="overviewData"
          color="neutral"
          variant="subtle"
          :label="`${overviewData.data.source_label || overviewData.data.source} · ${overviewData.data.symbols} 标的 · ${overviewData.data.days} 交易日`"
        />
      </div>
    </div>

    <UAlert
      v-if="outdated || overview.isError.value"
      color="warning"
      variant="subtle"
      icon="i-lucide-info"
      :title="outdated ? '当前后端版本过旧，请重启工作台' : '暂时无法连接工作台'"
      :description="outdated ? '已暂停发送。请双击新版启动工作台.command 打开兼容服务。' : '请检查服务是否已启动，然后刷新页面。'"
    />
    <UAlert
      v-else-if="overviewData && !overviewData.model.configured"
      color="warning"
      variant="subtle"
      icon="i-lucide-info"
      title="当前未配置模型"
      description="可先体验因子评估与合成 T+0 演练。验证并启用模型后，即可自由问答和讨论策略。"
    >
      <template #actions>
        <UButton to="/settings" size="xs" color="warning" variant="soft" label="去配置模型" />
      </template>
    </UAlert>

    <div class="grid gap-4 xl:h-[calc(100dvh-12.5rem)] xl:min-h-[600px]" :class="{ 'xl:grid-cols-[minmax(0,1fr)_440px]': showDetails }">
      <UCard
        class="min-h-[560px] xl:min-h-0"
        :ui="{ root: 'flex h-full min-h-0 flex-col', body: 'flex min-h-0 flex-1 flex-col p-0' }"
      >
        <div ref="messageList" class="min-h-0 flex-1 space-y-4 overflow-y-auto p-4 sm:p-5">
          <div v-if="runsPending" class="space-y-4">
            <USkeleton class="ml-auto h-10 w-2/3" />
            <USkeleton class="h-28 w-full" />
            <USkeleton class="ml-auto h-10 w-1/2" />
          </div>

          <UAlert v-else-if="runsError" color="error" variant="subtle" title="无法加载研究记录" :description="runsError">
            <template #actions>
              <UButton size="xs" color="error" variant="soft" label="重试" @click="runsQuery.refetch()" />
            </template>
          </UAlert>

          <div v-else-if="!runs.length" class="flex h-full flex-col items-center justify-center gap-4 py-12 text-center">
            <span class="grid size-14 place-items-center rounded-2xl bg-emerald-50 text-emerald-700">
              <UIcon name="i-lucide-sparkles" class="size-7" />
            </span>
            <div>
              <h3 class="text-base font-semibold text-slate-900">想了解什么？</h3>
              <p class="mx-auto mt-2 max-w-md text-sm leading-6 text-slate-500">
                输入问题，或点击下方示例，修改后发送。
              </p>
            </div>
          </div>

          <div v-else class="space-y-5">
            <RunMessage
              v-for="run in runs"
              :key="run.id"
              :run="run"
              @select="workspace.selectRun"
            />
          </div>
        </div>

        <div class="border-t border-slate-200 p-3 sm:p-4">
          <div class="mb-2 flex flex-wrap gap-1.5">
            <UButton
              v-for="example in examples"
              :key="example.label"
              size="xs"
              variant="soft"
              color="neutral"
              :label="example.label"
              :title="example.prompt"
              @click="workspace.draft = example.prompt"
            />
          </div>
          <UFormField name="prompt">
            <UTextarea
              v-model="workspace.draft"
              class="w-full"
              :rows="2"
              autoresize
              :maxlength="2000"
              :disabled="starting"
              placeholder="输入问题、因子评估需求或回测指令…"
              @keydown="onKeydown"
            />
          </UFormField>
          <div class="mt-2 flex items-center justify-between gap-3">
            <p class="text-xs text-slate-400">Ctrl/⌘ + Enter 发送</p>
            <UButton
              icon="i-lucide-send"
              :loading="starting"
              :disabled="!workspace.draft.trim() || !canSend"
              label="发送"
              @click="submit"
            />
          </div>
        </div>
      </UCard>

      <UCard
        v-if="showDetails && workspace.selectedRunId"
        class="min-h-[420px] xl:min-h-0"
        :ui="{ root: 'flex h-full min-h-0 flex-col', body: 'min-h-0 flex-1 overflow-y-auto p-4 sm:p-5' }"
      >
        <template #header>
          <div class="flex items-center justify-between gap-2">
            <h3 class="text-sm font-semibold">{{ selectedRun.data.value?.result?.kind === 'factor' ? '因子评估详情' : '研究详情' }}</h3>
            <UBadge
              color="neutral"
              variant="subtle"
              size="sm"
              :label="workspace.selectedRunId"
            />
          </div>
        </template>
        <RunInspector
          :run-id="workspace.selectedRunId"
          @finished="onFinished"
        />
      </UCard>
    </div>
  </div>
</template>
