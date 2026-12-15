<script setup lang="ts">
import { computed, reactive, watch } from 'vue'
import { useToast } from '@nuxt/ui/composables'
import { useOverviewQuery, useClearModelMutation, useConfigureModelMutation, useTestModelMutation } from '@/api/queries'
import { integer, shortTime } from '@/format'

const DEFAULT_BASE = 'https://api.openai.com/v1'
const toast = useToast()
const overview = useOverviewQuery()
const configure = useConfigureModelMutation()
const test = useTestModelMutation()
const clear = useClearModelMutation()

const form = reactive({ base: DEFAULT_BASE, model: '', key: '' })
const overviewData = computed(() => overview.data.value)
const overviewPending = computed(() => overview.isPending.value)
const model = computed(() => overviewData.value?.model)
const data = computed(() => overviewData.value?.data)
const saving = computed(() => configure.isPending.value)
const testing = computed(() => test.isPending.value)
const clearing = computed(() => clear.isPending.value)

watch(() => `${model.value?.configured}|${model.value?.base}|${model.value?.model}`, () => {
  const value = model.value
  if (!value) return
  form.base = value.base || DEFAULT_BASE
  form.model = value.model || ''
}, { immediate: true })

function message(error: unknown, fallback: string): string {
  return error instanceof Error ? error.message : fallback
}

async function save() {
  if (!form.base.trim() || !form.model.trim()) {
    toast.add({ title: '请填写接口根地址和模型名', color: 'warning' })
    return
  }
  try {
    await configure.mutateAsync({ base: form.base.trim(), model: form.model.trim(), key: form.key.trim() })
    form.key = ''
    toast.add({ title: '模型配置已保存', description: '配置仅保存在当前后端进程内存中。', color: 'success' })
  } catch (error) {
    toast.add({ title: '保存失败', description: message(error, '请检查输入。'), color: 'error' })
  }
}

async function ping() {
  if (!model.value?.configured) {
    toast.add({ title: '请先保存模型配置', color: 'warning' })
    return
  }
  try {
    await test.mutateAsync()
    toast.add({ title: '模型连接成功', color: 'success' })
  } catch (error) {
    toast.add({ title: '连接失败', description: message(error, '请检查接口和密钥。'), color: 'error' })
  }
}

async function forget() {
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
        配置一个兼容 Chat Completions 的模型接口，流水线会用它理解任务、选择因子、设计策略并撰写结论。未配置时使用内置规则。
      </p>
    </div>

    <div class="grid gap-4 xl:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)]">
      <UCard>
        <template #header>
          <div class="flex items-start justify-between gap-3">
            <div>
              <h3 class="text-sm font-semibold">模型接口</h3>
              <p class="mt-0.5 text-xs text-slate-400">非流式 Chat Completions；只有本机地址可以使用 HTTP。</p>
            </div>
            <UBadge
              :color="model?.configured ? 'success' : 'neutral'"
              variant="subtle"
              :label="model?.configured ? '已配置' : '未配置'"
            />
          </div>
        </template>

        <form class="space-y-4" @submit.prevent="save">
          <div class="grid gap-4 sm:grid-cols-2">
            <UFormField label="接口根地址" name="base" required>
              <UInput
                v-model="form.base"
                class="w-full"
                type="text"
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
              :disabled="clearing"
              :placeholder="model?.configured ? '同一接口下留空表示沿用当前密钥' : '远程接口必填'"
            />
          </UFormField>

          <div class="flex flex-wrap items-center gap-2">
            <UButton type="submit" :loading="saving" icon="i-lucide-save" label="保存配置" />
            <UButton
              v-if="model?.configured"
              type="button"
              color="neutral"
              variant="outline"
              :loading="testing"
              icon="i-lucide-plug-zap"
              label="测试连接"
              @click="ping"
            />
            <UButton
              v-if="model?.configured"
              type="button"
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
          密钥只保存在当前后端进程内存中，关闭服务后清除；不会写入 SQLite、日志或回测记录。模型输出只作为策略配置和研究结论，
          真实回测由后端在本地数据上执行。
        </div>
      </UCard>

      <div class="space-y-4">
        <UCard>
          <template #header>
            <h3 class="text-sm font-semibold">流水线如何调用模型</h3>
          </template>
          <ol class="space-y-3 text-sm text-slate-600">
            <li class="flex gap-3"><span class="grid size-6 shrink-0 place-items-center rounded-full bg-emerald-50 text-xs font-medium text-emerald-700">1</span><span>理解任务：提取研究目标、预测期与理由。</span></li>
            <li class="flex gap-3"><span class="grid size-6 shrink-0 place-items-center rounded-full bg-emerald-50 text-xs font-medium text-emerald-700">2</span><span>因子评估：DuckDB 计算 IC，结果作为上下文交给模型。</span></li>
            <li class="flex gap-3"><span class="grid size-6 shrink-0 place-items-center rounded-full bg-emerald-50 text-xs font-medium text-emerald-700">3</span><span>策略设计：模型从白名单因子和固定组合模板中选择配置。</span></li>
            <li class="flex gap-3"><span class="grid size-6 shrink-0 place-items-center rounded-full bg-emerald-50 text-xs font-medium text-emerald-700">4</span><span>回测执行：后端校验配置后在本地执行，模型不运行代码。</span></li>
            <li class="flex gap-3"><span class="grid size-6 shrink-0 place-items-center rounded-full bg-emerald-50 text-xs font-medium text-emerald-700">5</span><span>结论报告：模型根据真实回测指标撰写中文结论。</span></li>
          </ol>
        </UCard>

        <UCard>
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
