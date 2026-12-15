<script setup>
import { onMounted, ref } from 'vue'
import { request } from '../api'
import { formatQ, integer } from '../format'

const factor = ref(null)
const loading = ref(false)
const error = ref('')

async function load() {
  loading.value = true
  error.value = ''
  try {
    factor.value = await request('factor', {})
  } catch (problem) {
    error.value = problem.message
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <div>
    <div class="title">
      <h1>因子快照</h1>
      <p>按已登记指纹读取开发期因子快照。页面只读，展示聪明钱 Q 值，缺失值保持缺失。</p>
    </div>

    <div v-if="loading" class="notice">正在校验已登记的开发快照…</div>

    <div v-else-if="error" class="notice error">
      {{ error }}
      <button class="link" type="button" @click="load">重试</button>
    </div>

    <template v-else-if="factor">
      <section v-if="factor.available" class="metrics" aria-label="快照概况">
        <div class="metric">
          <span>标的数</span>
          <strong>{{ factor.stats.symbols }}</strong>
          <small>开发分区内去重</small>
        </div>
        <div class="metric">
          <span>交易日</span>
          <strong>{{ factor.stats.days }}</strong>
          <small>快照覆盖日期</small>
        </div>
        <div class="metric">
          <span>分钟线</span>
          <strong>{{ integer(factor.stats.bars) }}</strong>
          <small>仅用于核对</small>
        </div>
        <div class="metric">
          <span>有效 Q 值</span>
          <strong>{{ integer(factor.stats.valid) }}</strong>
          <small>缺失 {{ integer(factor.stats.missing) }}，不补值</small>
        </div>
      </section>

      <section class="panel">
        <div class="pad">
          <div class="row">
            <h2>已登记开发分区</h2>
            <span class="tag" :class="factor.available ? 'green' : 'red'">
              {{ factor.available ? '校验通过' : '不可用' }}
            </span>
          </div>
          <p v-if="factor.available">
            聪明钱 Q 值，固定使用 20% 成交阈值、10 日窗口；清单与文件指纹匹配后才展示。
          </p>
          <p v-else class="wrap">{{ factor.reason }}</p>
          <p v-if="factor.sha256" class="wrap">
            登记指纹 <code class="hash">{{ factor.sha256 }}</code>
          </p>
        </div>
      </section>

      <div v-if="factor.available" class="panel table-scroll">
        <table>
          <thead>
            <tr>
              <th>标的</th>
              <th>交易日</th>
              <th>聪明钱 Q</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in factor.rows" :key="row.code + row.day">
              <td>{{ row.code }}</td>
              <td>{{ row.day }}</td>
              <td :title="row.q === null ? '缺失' : String(row.q)">
                <span v-if="row.q === null" class="sub">—</span>
                <template v-else>{{ formatQ(row.q) }}</template>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>
  </div>
</template>
