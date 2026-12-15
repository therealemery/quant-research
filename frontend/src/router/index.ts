import { createRouter, createWebHistory } from 'vue-router'
import AppShell from '@/components/AppShell.vue'
import ChatPage from '@/pages/ChatPage.vue'
import BacktestsPage from '@/pages/BacktestsPage.vue'
import BacktestDetailPage from '@/pages/BacktestDetailPage.vue'
import FactorsPage from '@/pages/FactorsPage.vue'
import SettingsPage from '@/pages/SettingsPage.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/',
      component: AppShell,
      children: [
        { path: '', name: 'chat', component: ChatPage },
        { path: 'backtests', name: 'backtests', component: BacktestsPage },
        { path: 'backtests/:id', name: 'backtest', component: BacktestDetailPage, props: true },
        { path: 'factors', name: 'factors', component: FactorsPage },
        { path: 'settings', name: 'settings', component: SettingsPage },
      ],
    },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
})

export default router
