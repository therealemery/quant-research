<script setup>
import { computed } from 'vue'
import { store } from '../store'
import { go, openTrial } from '../actions'
import { decisionTone, statusTone, trialReason } from '../format'

const trials = computed(() => store.state?.trials ?? [])
</script>

<template>
  <div>
    <div class="title">
      <h1>全部试验</h1>
      <p>按账本顺序列出全部试验，包括失败、中断和重试；开发期判定只是候选资格，终审结论不在研究账本内。</p>
    </div>

    <div v-if="!trials.length" class="notice">
      还没有试验记录。
      <button class="link" type="button" @click="go('plans')">到研究计划运行下一轮</button>
    </div>

    <div v-else class="panel table-scroll">
      <table>
        <thead>
          <tr>
            <th>序号</th>
            <th>实验</th>
            <th>研究族</th>
            <th>状态</th>
            <th>开发期判定</th>
            <th>原因</th>
            <th>开始（UTC）</th>
            <th>结束（UTC）</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="trial in trials" :key="trial.number">
            <td>{{ trial.number }}</td>
            <td class="title-cell">
              <button class="link" type="button" :title="trial.spec_id" @click="openTrial(trial.number)">
                {{ trial.spec_id }}
              </button>
            </td>
            <td>{{ trial.family || '—' }}</td>
            <td>
              <span class="tag" :class="statusTone(trial.status)">{{ trial.status }}</span>
            </td>
            <td>
              <span v-if="trial.decision" class="tag" :class="decisionTone(trial.decision)">{{ trial.decision }}</span>
              <span v-else class="sub">—</span>
            </td>
            <td class="cell-reason" :title="trialReason(trial)">{{ trialReason(trial) || '—' }}</td>
            <td>{{ trial.started_at || '—' }}</td>
            <td>{{ trial.finished_at || '—' }}</td>
            <td>
              <button class="link" type="button" @click="openTrial(trial.number)">证据</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
