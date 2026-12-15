<script setup>
import { onMounted, reactive, ref } from 'vue'
import { request } from '../api'
import { openNew } from '../actions'
import { notify } from '../ui'

const DEFAULT_BASE = 'https://api.openai.com/v1'

const settings = ref(null)
const loading = ref(true)
const loadError = ref('')
const form = reactive({ base: DEFAULT_BASE, model: '', key: '' })
const saving = ref(false)
const action = ref('')
const configureError = ref('')
const idea = ref('')
const draftError = ref('')
const draft = ref(null)

function apply(data) {
  settings.value = data
  form.base = data.base || DEFAULT_BASE
  form.model = data.model || ''
  form.key = ''
}

async function load() {
  loading.value = true
  loadError.value = ''
  try {
    apply(await request('settings', {}))
  } catch (problem) {
    loadError.value = problem.message
  } finally {
    loading.value = false
  }
}

async function configure() {
  configureError.value = ''
  if (!form.base.trim() || !form.model.trim()) {
    configureError.value = '请填写接口根地址和模型名。'
    return
  }
  saving.value = true
  try {
    const data = await request('configure', {
      base: form.base.trim(),
      model: form.model.trim(),
      key: form.key.trim(),
    })
    apply(data)
    draft.value = null
    notify('模型配置已保存到当前会话内存。')
  } catch (problem) {
    configureError.value = problem.message
  } finally {
    saving.value = false
  }
}

async function forget() {
  configureError.value = ''
  action.value = 'forget'
  try {
    apply(await request('forget', {}))
    draft.value = null
    notify('模型配置已清除。')
  } catch (problem) {
    configureError.value = problem.message
  } finally {
    action.value = ''
  }
}

async function ping() {
  configureError.value = ''
  action.value = 'ping'
  try {
    const result = await request('ping', { revision: settings.value.revision })
    notify(result.ok ? '模型连接成功。' : '模型已响应。')
  } catch (problem) {
    configureError.value = problem.message
  } finally {
    action.value = ''
  }
}

async function makeDraft() {
  draftError.value = ''
  const text = idea.value.trim()
  if (!text) {
    draftError.value = '请先写下研究想法。'
    return
  }
  if (!settings.value?.configured) {
    draftError.value = '请先配置模型接口。'
    return
  }
  action.value = 'draft'
  try {
    draft.value = await request('draft', { revision: settings.value.revision, idea: text })
    notify('已生成研究草案，请核对后再登记。')
  } catch (problem) {
    draftError.value = problem.message
  } finally {
    action.value = ''
  }
}

function useDraft() {
  openNew({
    title: draft.value.title,
    hypothesis: draft.value.hypothesis,
    thresholds: draft.value.thresholds,
  })
}

onMounted(load)
</script>

<template>
  <div>
    <div class="title">
      <h1>模型助手</h1>
      <p>可选地接入一个 Chat Completions 接口，只在需要时把研究想法发出去换回一份研究草案；不训练、不执行代码、不写账本。</p>
    </div>

    <div v-if="loading" class="notice">正在读取当前会话的模型配置…</div>

    <div v-else-if="loadError" class="notice error">
      {{ loadError }}
      <button class="link" type="button" @click="load">重试</button>
    </div>

    <template v-else-if="settings">
      <div class="notice">
        模型配置只保存在当前工作台进程内存中，关闭工作台后清除。密钥不会写入账本，也不会出现在页面、日志或证据中；模型输出只作为草案，需你确认后才会登记。
      </div>

      <section class="panel">
        <div class="pad">
          <div class="row">
            <div>
              <h2>模型接口</h2>
              <p>兼容非流式 Chat Completions 的接口。只有本机地址可以使用 HTTP，其余必须是 HTTPS。</p>
            </div>
            <span class="tag" :class="settings.configured ? 'green' : ''">
              {{ settings.configured ? '已配置' : '未配置' }}
            </span>
          </div>

          <form class="narrow" @submit.prevent="configure">
            <div class="two">
              <label>
                接口根地址
                <input
                  v-model="form.base"
                  type="text"
                  inputmode="url"
                  autocomplete="off"
                  spellcheck="false"
                  placeholder="https://api.openai.com/v1"
                  required
                >
              </label>
              <label>
                模型名
                <input
                  v-model="form.model"
                  type="text"
                  autocomplete="off"
                  spellcheck="false"
                  placeholder="接口中的 model 字段"
                  required
                >
              </label>
            </div>
            <label>
              API 密钥
              <input
                v-model="form.key"
                type="password"
                autocomplete="new-password"
                spellcheck="false"
                :placeholder="settings.configured ? '留空表示不更换密钥；本机接口可留空' : '远程接口必填；本机接口可留空'"
              >
            </label>
            <p class="sub">
              密钥只保存在当前会话内存中。保存新配置会替换当前配置并生成新的配置修订。
            </p>
            <p v-if="configureError" class="error-text" role="alert">{{ configureError }}</p>
            <div class="actions">
              <button class="primary" type="submit" :disabled="saving || action === 'forget'">
                {{ saving ? '保存中…' : settings.configured ? '更新配置' : '保存配置' }}
              </button>
              <button
                v-if="settings.configured"
                type="button"
                :disabled="action === 'ping'"
                @click="ping"
              >{{ action === 'ping' ? '测试中…' : '测试连接' }}</button>
              <button
                v-if="settings.configured"
                type="button"
                :disabled="action === 'forget'"
                @click="forget"
              >{{ action === 'forget' ? '清除中…' : '清除配置' }}</button>
            </div>
            <p v-if="settings.configured" class="sub">
              当前接口 {{ settings.base }} · 模型 {{ settings.model }}
            </p>
          </form>

          <details v-if="settings.configured">
            <summary>查看固定系统提示</summary>
            <pre>{{ settings.prompt }}</pre>
          </details>
        </div>
      </section>

      <section class="panel">
        <div class="pad">
          <h2>研究草案</h2>
          <p>描述一个 A 股底仓做 T 的想法。模型只返回标题、假设、阈值与反例，阈值与字段通过校验后才展示。</p>
          <label class="field">
            研究想法
            <textarea
              v-model="idea"
              rows="4"
              maxlength="2000"
              :disabled="!settings.configured || action === 'draft'"
              placeholder="例如：早盘急跌后尾盘部分回归，用 100 和 300 基点两档阈值比较。"
            ></textarea>
          </label>
          <p v-if="!settings.configured" class="sub">保存模型配置后才能生成草案。</p>
          <div class="actions">
            <button
              class="primary"
              type="button"
              :disabled="!settings.configured || action === 'draft' || !idea.trim()"
              @click="makeDraft"
            >{{ action === 'draft' ? '生成中…' : '生成草案' }}</button>
            <span class="sub">生成会按需调用你在上方配置的模型接口。</span>
          </div>
          <p v-if="draftError" class="error-text" role="alert">{{ draftError }}</p>

          <div v-if="draft" class="draft">
            <h2>{{ draft.title }}</h2>
            <div class="kv">
              <span>假设</span>
              <div class="wrap">{{ draft.hypothesis }}</div>
            </div>
            <div class="kv">
              <span>阈值</span>
              <strong>{{ draft.thresholds.join(' / ') }} bp</strong>
            </div>
            <div class="kv">
              <span>反例与风险</span>
              <div class="wrap">{{ draft.critique }}</div>
            </div>
            <div class="actions">
              <button class="primary" type="button" @click="useDraft">用此草案新建研究</button>
              <span class="sub">仍会打开登记表单，由你确认预算和统计门槛。</span>
            </div>
          </div>
        </div>
      </section>
    </template>
  </div>
</template>
