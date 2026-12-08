import { useQuery, useQueryClient } from '@tanstack/react-query'
import { apiGet, apiPost } from './api'
import type {
  AppSettings,
  Asset,
  QueueJob,
  ReCaVSRStatus,
  RelayStatus,
  StoryDetail,
  StorySummary,
  TtsEngine,
  TvChannelResponse,
  TvShowDetail,
  TvShowState,
  TvShowSummary,
} from '../types'

export const queryKeys = {
  history: ['history'] as const,
  settings: ['settings'] as const,
  ttsEngines: ['tts', 'engines'] as const,
  comfyStatus: ['comfy', 'status'] as const,
  ollamaStatus: ['ollama', 'status'] as const,
  songCapabilities: ['songs', 'capabilities'] as const,
  stemCapabilities: ['stems', 'capabilities'] as const,
  capabilities: ['comfy', 'capabilities'] as const,
  characters: ['characters'] as const,
  stories: ['stories'] as const,
  story: (id: string) => ['stories', id] as const,
  tvShows: ['tv', 'shows'] as const,
  tvShow: (id: string) => ['tv', 'shows', id] as const,
  tvShowState: (id: string) => ['tv', 'shows', id, 'state'] as const,
  tvChannel: ['tv', 'channel'] as const,
}

export function useHistory(options?: { refetchInterval?: number | false }) {
  return useQuery({
    queryKey: queryKeys.history,
    queryFn: () => apiGet<Asset[]>('/history'),
    staleTime: 10_000,
    refetchInterval: options?.refetchInterval ?? false,
  })
}

export function useServerJobs() {
  return useQuery({
    queryKey: ['jobs'],
    queryFn: async () => {
      const response = await apiGet<{ jobs?: QueueJob[] }>('/jobs')
      return response.jobs ?? []
    },
    refetchInterval: 3_000,
    staleTime: 0,
  })
}

export function useSettings() {
  return useQuery({
    queryKey: queryKeys.settings,
    queryFn: () => apiGet<AppSettings>('/settings'),
    staleTime: 30_000,
  })
}

export function useUpdateSettings() {
  const queryClient = useQueryClient()
  return async (updates: Partial<AppSettings>) => {
    const result = await apiPost<{ success?: boolean; settings?: AppSettings }>('/settings', updates)
    if (result.settings) queryClient.setQueryData(queryKeys.settings, result.settings)
    else queryClient.invalidateQueries({ queryKey: queryKeys.settings })
    return result
  }
}

export function useTtsEngines() {
  return useQuery({
    queryKey: queryKeys.ttsEngines,
    queryFn: async () => {
      const response = await apiGet<{ engines?: TtsEngine[] }>('/tts/engines')
      return response.engines ?? []
    },
    staleTime: 60_000,
  })
}

export function useComfyStatus() {
  return useQuery({
    queryKey: queryKeys.comfyStatus,
    queryFn: () => apiGet<{ connected: boolean; url?: string }>('/comfy/status'),
    refetchInterval: 20_000,
  })
}

export function useOllamaStatus() {
  return useQuery({
    queryKey: queryKeys.ollamaStatus,
    queryFn: () =>
      apiGet<{ connected: boolean; url?: string; model?: string; timeout?: number }>(
        '/ollama/status',
      ),
    refetchInterval: 20_000,
  })
}

export function useSongCapabilities() {
  return useQuery({
    queryKey: queryKeys.songCapabilities,
    queryFn: () =>
      apiGet<{
        available: boolean
        cover_available: boolean
        comfy_connected: boolean
        comfy_url: string
        node_installed: boolean
        missing: string[]
      }>('/songs/capabilities'),
    refetchInterval: 30_000,
  })
}

export function useStemCapabilities() {
  return useQuery({
    queryKey: queryKeys.stemCapabilities,
    queryFn: () =>
      apiGet<{
        available: boolean
        comfy_connected: boolean
        node_installed: boolean
        model?: string
        error?: string
      }>('/stems/capabilities'),
    refetchInterval: 30_000,
  })
}

export function useRelayCapabilities() {
  return useQuery({
    queryKey: queryKeys.capabilities,
    queryFn: async () => {
      const response = await apiGet<{
        relayvsr?: RelayStatus
        recavsr?: ReCaVSRStatus
        video_upscale?: string
      }>('/comfy/capabilities')
      return response
    },
    staleTime: 20_000,
  })
}

export function useCharacters() {
  return useQuery({
    queryKey: queryKeys.characters,
    queryFn: async () => {
      const response = await apiGet<{ characters?: Asset[] }>('/characters')
      return response.characters ?? []
    },
    staleTime: 10_000,
  })
}

export function useStories() {
  return useQuery({
    queryKey: queryKeys.stories,
    queryFn: async () => {
      const response = await apiGet<{ stories?: StorySummary[] }>('/stories')
      return response.stories ?? []
    },
    staleTime: 5_000,
  })
}

export function useStory(id?: string | null) {
  return useQuery({
    queryKey: queryKeys.story(id ?? ''),
    queryFn: () => apiGet<StoryDetail>(`/stories/${id}`),
    enabled: Boolean(id),
    staleTime: 5_000,
  })
}

export function useTvShows() {
  return useQuery({
    queryKey: queryKeys.tvShows,
    queryFn: () => apiGet<{ shows: TvShowSummary[] }>('/tv/shows'),
    staleTime: 5_000,
  })
}

export function useTvShow(id?: string | null) {
  return useQuery({
    queryKey: queryKeys.tvShow(id ?? ''),
    queryFn: () => apiGet<TvShowDetail>(`/tv/shows/${id}`),
    enabled: Boolean(id),
    staleTime: 5_000,
  })
}

export function useTvShowState(id?: string | null, refetchInterval?: number | false) {
  return useQuery({
    queryKey: queryKeys.tvShowState(id ?? ''),
    queryFn: () => apiGet<TvShowState>(`/tv/shows/${id}/state`, { cache: 'no-store' }),
    enabled: Boolean(id),
    staleTime: 0,
    refetchInterval: refetchInterval ?? false,
  })
}

export function useTvChannel(refetchInterval?: number | false) {
  return useQuery({
    queryKey: queryKeys.tvChannel,
    queryFn: () => apiGet<TvChannelResponse>('/tv/channel', { cache: 'no-store' }),
    staleTime: 0,
    refetchInterval: refetchInterval ?? false,
  })
}
