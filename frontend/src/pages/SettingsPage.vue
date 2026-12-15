<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { useToast } from '@nuxt/ui/composables'
import { useOverviewQuery, useClearModelMutation, verifyModel } from '@/api/queries'
import { integer, shortTime } from '@/format'
import ResearchScopeCard from '@/components/ResearchScopeCard.vue'

const DEFAULT_BASE = 'https://api.openai.com/v1'
const toast = useToast()
const overview = useOverviewQuery()
const saving = ref(false)
const failure = ref('')
const clear = useClearModelMutation()

const form = reactive({ base: DEFAULT_BASE, model: '', key: '' })
const overviewData = computed(() => overview.data.value)
const overviewPending = computed(() => overview.isPending.value)
const model = computed(() => overviewData.value?.model)
const data = computed(() => overviewData.value?.data)
const outdated = computed(() => Boolean(model.value && model.value.verified === undefined))
const clearing = computed(() => clear.isPending.value)

watch(() => model.value?.revision, () => {
  const value = model.value
  if (!value) return
  form.base = value.base || DEFAULT_BASE
  form.model = value.model || ''
  form.key = ''
}, { immediate: true })

function message(error: unknown, fallback: string): string {
  return error instanceof Error ? error.message : fallback
}

async function save() {
  if (saving.value || clearing.value || !model.value || outdated.value) return
  if (!form.base.trim() || !form.model.trim()) {
    toast.add({ title: '请填写接口根地址和模型名', color: 'warning' })
    return
  }
  failure.value = ''
  saving.value = true
  try {
    const active = await verifyModel({ base: form.base.trim(), model: form.model.trim(), key: form.key.trim() })
    if (!active.verified) throw new Error('未收到验证结果，请检查后端版本。')
    form.key = ''
    await overview.refetch()
    toast.add({ title: '模型已验证并启用', description: active.model, color: 'success' })
  } catch (error) {
    failure.value = message(error, '请检查接口地址、模型名与密钥。')
  } finally {
    saving.value = false
  }
}

async function forget() {
  if (saving.value || clearing.value) return
  failure.value = ''
  try {
    await clear.mutateAsync()
    form.base = DEFAULT_BASE
    form.model = ''
    form.key = ''
    toast.add({ title: '模型配置已清除', color: 'success' })
  } catch (error) {
    toast.add({ title: '清除失败', description: message(error, '请稍后重试。'), color: 'error' })
  }
}
</script>

<template>
  <div class="space-y-5">
    <div>
      <p class="text-sm font-medium text-emerald-700">Settings</p>
      <h2 class="mt-1 text-2xl font-semibold tracking-tight text-slate-900">模型与数据</h2>
      <p class="mt-2 max-w-3xl text-sm leading-6 text-slate-500">
        选择研究使用的行情范围。配置兼容 Chat Completions 的模型后，可用自然语言提问和讨论策略。
      </p>
    </div>

    <ResearchScopeCard
      v-if="data?.source === 'quant-data' && data.catalog && data.scope"
      :data="data"
      :catalog="data.catalog"
      :scope="data.scope"
    />

    <div class="grid gap-4 xl:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)]">
      <UCard>
        <template #header>
          <div class="flex items-start justify-between gap-3">
            <div>
              <h3 class="text-sm font-semibold">模型接口</h3>
              <p class="mt-0.5 text-xs text-slate-400">填写根地址，例如 https://api.openai.com/v1。请勿追加 /chat/completions。仅本机支持 HTTP。</p>
            </div>
            <UBadge
              :color="model?.verified ? 'success' : 'neutral'"
              variant="subtle"
              :label="model?.verified ? '已验证' : model?.configured ? '未验证' : '未配置'"
            />
          </div>
        </template>

        <UAlert v-if="overview.isError.value" color="error" variant="subtle" title="无法读取配置，请检查本机工作台是否仍在运行" />
        <UAlert v-else-if="outdated" color="warning" variant="subtle" title="请重启工作台后刷新页面以启用模型验证" />
        <form class="space-y-4" @submit.prevent="save">
          <div class="grid gap-4 sm:grid-cols-2">
            <UFormField label="接口根地址" name="base" required>
              <UInput
                v-model="form.base"
                class="w-full"
                type="text"
                :disabled="saving || clearing || !model || outdated"
                autocomplete="off"
                spellcheck="false"
                placeholder="https://api.openai.com/v1"
              />
            </UFormField>
            <UFormField label="模型名" name="model" required>
              <UInput
                v-model="form.model"
                class="w-full"
                type="text"
                :disabled="saving || clearing || !model || outdated"
                autocomplete="off"
                spellcheck="false"
                placeholder="接口中的 model 字段"
              />
            </UFormField>
          </div>
          <UFormField label="API 密钥" name="key" description="同一接口下留空表示沿用当前密钥；更换接口时需重新填写，本机接口可以免密。">
            <UInput
              v-model="form.key"
              class="w-full"
              type="password"
              autocomplete="new-password"
              spellcheck="false"
              :disabled="saving || clearing || !model || outdated"
              :placeholder="model?.configured ? '同一接口下留空表示沿用当前密钥' : '远程接口必填'"
            />
          </UFormField>

          <p class="text-xs leading-5 text-slate-500">
            验证会发送固定测试问题，检查模型能否返回结构化结果，不附带历史对话或行情，可能产生少量费用。验证通过后才会替换当前配置。
          </p>
          <UAlert v-if="failure" color="error" variant="subtle" title="模型验证失败" :description="failure" />
          <div class="flex flex-wrap items-center gap-2">
            <UButton
              type="submit"
              :loading="saving"
              :disabled="clearing || !model || outdated"
              icon="i-lucide-plug-zap"
              :label="saving ? '正在验证…' : '验证并启用'"
            />
            <UButton v-if="model?.verified" to="/" variant="soft" icon="i-lucide-message-square-text" label="去研究对话" />
            <UButton
              v-if="model?.configured"
              type="button"
              :disabled="saving"
              color="error"
              variant="outline"
              :loading="clearing"
              icon="i-lucide-trash-2"
              label="清除配置"
              @click="forget"
            />
          </div>
          <p v-if="model?.configured" class="text-xs text-slate-400">
            当前接口 {{ model.base }} · 模型 {{ model.model }}
          </p>
        </form>

        <div class="mt-4 rounded-xl bg-slate-50 p-3 text-xs leading-5 text-slate-500">
          密钥仅保留在本机服务内存，重启后需重新填写。使用模型时，接口会收到你的问题、近期对话和相关研究摘要。请勿输入账号、持仓等敏感信息。
        </div>
      </UCard>

      <div class="space-y-4">
        <UCard>
          <template #header>
            <h3 class="text-sm font-semibold">模型如何处理请求</h3>
          </template>
          <ol class="space-y-3 text-sm text-slate-600">
            <li class="flex gap-3"><span class="grid size-6 shrink-0 place-items-center rounded-full bg-emerald-50 text-xs font-medium text-emerald-700">1</span><span>普通问题直接回答。策略不明确时，先追问具体需求。</span></li>
            <li class="flex gap-3"><span class="grid size-6 shrink-0 place-items-center rounded-full bg-emerald-50 text-xs font-medium text-emerald-700">2</span><span>只评估因子时，展示本地计算的 IC，流程到此结束。</span></li>
            <li class="flex gap-3"><span class="grid size-6 shrink-0 place-items-center rounded-full bg-emerald-50 text-xs font-medium text-emerald-700">3</span><span>需要回测时，模型在支持的因子与策略模板内选择配置。</span></li>
            <li class="flex gap-3"><span class="grid size-6 shrink-0 place-items-center rounded-full bg-emerald-50 text-xs font-medium text-emerald-700">4</span><span>本地执行回测。底仓 T+0 演练单独使用合成数据。</span></li>
            <li class="flex gap-3"><span class="grid size-6 shrink-0 place-items-center rounded-full bg-emerald-50 text-xs font-medium text-emerald-700">5</span><span>日线回测完成后，可以在对话中打开净值与成交明细。</span></li>
          </ol>
        </UCard>

        <UCard v-if="data?.source !== 'quant-data'">
          <template #header>
            <div class="flex items-center justify-between">
              <h3 class="text-sm font-semibold">本地数据</h3>
              <UBadge
                v-if="data"
                color="success"
                variant="subtle"
                :label="data.source_label || data.source"
              />
            </div>
          </template>
          <div v-if="overviewPending" class="space-y-2">
            <USkeleton class="h-5 w-full" />
            <USkeleton class="h-5 w-full" />
          </div>
          <template v-else-if="data">
            <dl class="space-y-2.5 text-sm">
              <div class="flex justify-between gap-3"><dt class="text-slate-400">区间</dt><dd>{{ data.first_day }} 至 {{ data.last_day }}（{{ data.days }} 个交易日）</dd></div>
              <div class="flex justify-between gap-3"><dt class="text-slate-400">标的</dt><dd>{{ data.symbols }} 只</dd></div>
              <div class="flex justify-between gap-3"><dt class="text-slate-400">日线 / 分钟线</dt><dd>{{ integer(data.daily_bars) }} / {{ integer(data.minute_bars) }}</dd></div>
              <div class="flex justify-between gap-3"><dt class="text-slate-400">因子值</dt><dd>{{ integer(data.factor_rows) }} 行</dd></div>
              <div class="flex justify-between gap-3"><dt class="text-slate-400">因子</dt><dd class="text-right">{{ data.factor_names.join('、') }}</dd></div>
              <div class="flex justify-between gap-3"><dt class="text-slate-400">初始化时间</dt><dd>{{ shortTime(data.seeded_at) }}</dd></div>
            </dl>
            <p class="mt-3 text-xs leading-5 text-slate-400">
              行情与因子值：Parquet 文件由 DuckDB 查询；运行与回测记录：SQLite。
            </p>
          </template>
        </UCard>
      </div>
    </div>
  </div>
</template>
