<script setup lang="ts">
import { computed, watch } from 'vue'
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

const examples = [
  { label: '5 日反转', prompt: '研究一个 5 日反转因子，比较 5 日和 10 日调仓。' },
  { label: '10 日动量', prompt: '用 10 日动量因子做多头部股票，每 5 个交易日调仓并回测。' },
  { label: '聪明钱 Q', prompt: '分析聪明钱 Q 因子的预测能力，设计一个低换手策略。' },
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
  if (!text || starting.value) return
  try {
    const run = await startRun.mutateAsync(text)
    workspace.draft = ''
    workspace.selectRun(run.id)
  } catch (error) {
    toast.add({
      title: '无法启动研究',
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
        <p class="text-sm font-medium text-emerald-700">LLM Research Pipeline</p>
        <h2 class="mt-1 text-2xl font-semibold tracking-tight text-slate-900">研究对话</h2>
        <p class="mt-2 max-w-3xl text-sm leading-6 text-slate-500">
          用自然语言描述你的因子或策略想法。流水线依次执行
          <span class="font-medium text-slate-700">理解任务 → 因子评估 → 策略设计 → 回测执行 → 结论报告</span>，
          每一步产物都会保留在运行记录中。
        </p>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <UBadge color="primary" variant="subtle" icon="i-lucide-workflow" label="5 步流水线" />
        <UBadge
          v-if="overviewData"
          color="neutral"
          variant="subtle"
          :label="`${overviewData.data.symbols} 标的 · ${overviewData.data.days} 交易日`"
        />
      </div>
    </div>

    <UAlert
      v-if="overviewData && !overviewData.model.configured"
      color="warning"
      variant="subtle"
      icon="i-lucide-info"
      title="当前未配置模型"
      description="现在会用内置规则跑通完整流水线；配置 Chat Completions 兼容接口后，由 LLM 理解任务、选择因子、设计策略并撰写结论。"
    >
      <template #actions>
        <UButton to="/settings" size="xs" color="warning" variant="soft" label="去配置模型" />
      </template>
    </UAlert>

    <div class="grid gap-4 xl:h-[calc(100dvh-12.5rem)] xl:min-h-[600px] xl:grid-cols-[minmax(0,1fr)_440px]">
      <UCard
        class="min-h-[560px] xl:min-h-0"
        :ui="{ root: 'flex h-full min-h-0 flex-col', body: 'flex min-h-0 flex-1 flex-col p-0' }"
      >
        <div class="min-h-0 flex-1 space-y-4 overflow-y-auto p-4 sm:p-5">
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
              <h3 class="text-base font-semibold text-slate-900">开始一次量化研究</h3>
              <p class="mx-auto mt-2 max-w-md text-sm leading-6 text-slate-500">
                在下方输入你的研究想法，也可以点击一条示例填入。流水线会评估本地因子、设计排序组合策略并执行回测。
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
          <p class="mb-2 text-xs text-slate-400">
            示例：研究一个 5 日反转因子，比较 5 日和 10 日调仓。
          </p>
          <UFormField name="prompt">
            <UTextarea
              v-model="workspace.draft"
              class="w-full"
              :rows="2"
              autoresize
              :maxlength="2000"
              :disabled="starting"
              placeholder="例如：研究一个 5 日反转因子，比较 5 日和 10 日调仓，给出回测结果。"
              @keydown="onKeydown"
            />
          </UFormField>
          <div class="mt-2 flex items-center justify-between gap-3">
            <p class="text-xs text-slate-400">Ctrl/⌘ + Enter 发送 · 每次提交启动一轮完整流水线</p>
            <UButton
              icon="i-lucide-send"
              :loading="starting"
              :disabled="!workspace.draft.trim()"
              label="开始研究"
              @click="submit"
            />
          </div>
        </div>
      </UCard>

      <UCard
        class="min-h-[420px] xl:min-h-0"
        :ui="{ root: 'flex h-full min-h-0 flex-col', body: 'min-h-0 flex-1 overflow-y-auto p-4 sm:p-5' }"
      >
        <template #header>
          <div class="flex items-center justify-between gap-2">
            <h3 class="text-sm font-semibold">流水线详情</h3>
            <UBadge
              v-if="workspace.selectedRunId"
              color="neutral"
              variant="subtle"
              size="sm"
              :label="workspace.selectedRunId"
            />
          </div>
        </template>
        <RunInspector
          v-if="workspace.selectedRunId"
          :run-id="workspace.selectedRunId"
          @finished="onFinished"
        />
        <div v-else class="flex h-full min-h-[220px] flex-col items-center justify-center gap-3 text-center text-sm text-slate-400">
          <UIcon name="i-lucide-list-tree" class="size-8" />
          <p>输入研究需求后，这里会实时展示<br>每一步的进度与产物。</p>
        </div>
      </UCard>
    </div>
  </div>
</template>
