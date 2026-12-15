import { computed, toValue, type MaybeRefOrGetter } from 'vue'
import { useMutation, useQuery, useQueryClient } from '@tanstack/vue-query'
import { api } from './client'
import type {
  Backtest, BacktestSummary, DataOverview, FactorEvaluation, ModelView, Overview, ResearchScope, Review, Run,
} from './types'

export function useOverviewQuery() {
  return useQuery({
    queryKey: ['overview'],
    queryFn: async (): Promise<Overview> => api.get<Overview>('/api/overview'),
    refetchInterval: 15_000,
  })
}

export function useUpdateScope() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: async (scope: ResearchScope) =>
      (await api.post<{ data: DataOverview }>('/api/scope', scope)).data,
    onSuccess: async (data) => {
      await client.cancelQueries({ queryKey: ['overview'] })
      client.setQueryData<Overview>(['overview'], (old) => old && { ...old, data })
      client.removeQueries({ queryKey: ['factors'], type: 'inactive' })
      await client.invalidateQueries({ queryKey: ['factors'] })
    },
  })
}

export function useRunsQuery() {
  return useQuery({
    queryKey: ['runs'],
    queryFn: async (): Promise<Run[]> => (await api.get<{ runs: Run[] }>('/api/runs')).runs,
    refetchInterval: 4_000,
  })
}

export function useRunQuery(id: MaybeRefOrGetter<string | null>) {
  return useQuery({
    queryKey: computed(() => ['run', toValue(id)] as const),
    queryFn: async (): Promise<Run> => {
      const value = toValue(id)
      if (!value) throw new Error('缺少运行编号')
      return (await api.get<{ run: Run }>(`/api/runs/${value}`)).run
    },
    enabled: computed(() => Boolean(toValue(id))),
    refetchInterval: (query) => {
      const status = (query.state.data as Run | undefined)?.status
      return status === 'queued' || status === 'running' ? 1_000 : false
    },
  })
}

export function useStartRunMutation() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: async (prompt: string) =>
      (await api.post<{ run: Run }>('/api/runs', { prompt })).run,
    onSuccess: (run) => {
      client.setQueryData(['run', run.id], run)
      void client.invalidateQueries({ queryKey: ['runs'] })
      void client.invalidateQueries({ queryKey: ['overview'] })
    },
  })
}

export function useFactorsQuery(horizon: MaybeRefOrGetter<number>) {
  return useQuery({
    queryKey: computed(() => ['factors', toValue(horizon)] as const),
    queryFn: async (): Promise<{ horizon: number; factors: FactorEvaluation[] }> =>
      api.get(`/api/factors?horizon=${toValue(horizon)}`),
    staleTime: 60_000,
  })
}

export function useBacktestsQuery() {
  return useQuery({
    queryKey: ['backtests'],
    queryFn: async (): Promise<BacktestSummary[]> =>
      (await api.get<{ backtests: BacktestSummary[] }>('/api/backtests')).backtests,
    staleTime: 30_000,
  })
}

export function useBacktestQuery(id: MaybeRefOrGetter<string>) {
  return useQuery({
    queryKey: computed(() => ['backtest', toValue(id)] as const),
    queryFn: async (): Promise<Backtest> => {
      const value = toValue(id)
      return (await api.get<{ backtest: Backtest }>(`/api/backtests/${value}`)).backtest
    },
    staleTime: Infinity,
    gcTime: 30 * 60_000,
  })
}

export function useReviewQuery(backtestId: MaybeRefOrGetter<string>, code: MaybeRefOrGetter<string>) {
  return useQuery({
    queryKey: computed(() => ['review', toValue(backtestId), toValue(code)] as const),
    queryFn: async (): Promise<Review> => {
      const id = toValue(backtestId)
      const symbol = toValue(code)
      return api.get<Review>(
        `/api/backtests/${encodeURIComponent(id)}/review?code=${encodeURIComponent(symbol)}`,
      )
    },
    enabled: computed(() => Boolean(toValue(backtestId)) && Boolean(toValue(code))),
    staleTime: Infinity,
    gcTime: 30 * 60_000,
  })
}

// Keep the secret out of the query and mutation caches.
export async function verifyModel(payload: { base: string; model: string; key: string }) {
  const { model } = await api.post<{ model: ModelView }>('/api/model', { ...payload, verify: true })
  return model
}

export function useClearModelMutation() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: async (): Promise<ModelView> =>
      (await api.delete<{ model: ModelView }>('/api/model')).model,
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ['overview'] })
    },
  })
}
