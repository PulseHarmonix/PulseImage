import { useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import {
  Film,
  Image as ImageIcon,
  Link2,
  MonitorPlay,
  Pause,
  Play,
  Plus,
  Radio,
  Repeat,
  Square,
  Trash2,
  TriangleAlert,
  Tv,
} from 'lucide-react'
import { apiDelete, apiPatch, apiPost, mediaUrl, streamPageUrl } from '../lib/api'
import { queryKeys, useTvChannel, useTvShow, useTvShows } from '../lib/queries'
import { PageContainer } from '../components/shell/PageContainer'
import { PageHeader } from '../components/shell/PageHeader'
import { Badge, Button, Dialog, DialogContent, EmptyState, IconButton, Input, Select, Spinner } from '../components/ui'
import { TvAssetPickerDialog } from '../components/tv/TvAssetPickerDialog'
import { TvItemCard } from '../components/tv/TvItemCard'
import { cn, formatDuration } from '../lib/utils'
import { useUiStore } from '../stores/ui'
import { confirmAction } from '../stores/confirm'
import type {
  Asset,
  TvChannelResponse,
  TvShowDetail,
  TvShowItem,
  TvShowRole,
  TvShowSettings,
  TvShowSummary,
} from '../types'

function Toggle({
  checked,
  onChange,
  label,
}: {
  checked: boolean
  onChange: () => void
  label: string
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      onClick={onChange}
      className={cn(
        'relative h-6 w-11 rounded-full border transition',
        checked ? 'border-lime/60 bg-lime/25' : 'border-line bg-white/[0.06]',
      )}
    >
      <span
        className={cn(
          'absolute top-0.5 size-4 rounded-full transition',
          checked ? 'left-[22px] bg-lime' : 'left-0.5 bg-text-3',
        )}
      />
    </button>
  )
}

function roleLabel(role: TvShowRole | undefined): string {
  return role === 'pause' ? 'Pause' : role === 'fault' ? 'Fault' : 'Normal'
}

function roleTone(role: TvShowRole | undefined): 'lime' | 'warning' | 'danger' {
  return role === 'pause' ? 'warning' : role === 'fault' ? 'danger' : 'lime'
}

function RangeControl({
  label,
  min,
  max,
  value,
  display,
  onChange,
  onCommit,
}: {
  label: string
  min: number
  max: number
  value: number
  display: string
  onChange: (value: number) => void
  onCommit: (value: number) => void
}) {
  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between text-[11px]">
        <span className="font-medium text-text-2">{label}</span>
        <span className="text-text-3">{display}</span>
      </div>
      <input
        type="range"
        aria-label={label}
        aria-valuetext={display}
        min={min}
        max={max}
        value={value}
        onChange={(event) => onChange(Number(event.target.value))}
        onPointerUp={(event) => onCommit(Number(event.currentTarget.value))}
        onBlur={(event) => onCommit(Number(event.currentTarget.value))}
        className="w-full accent-lime"
      />
    </div>
  )
}

export function TvModePage() {
  const queryClient = useQueryClient()
  const toast = useUiStore((state) => state.toast)

  const showsQuery = useTvShows()
  const shows = showsQuery.data?.shows ?? []

  const channelQuery = useTvChannel(2000)
  const channel = channelQuery.data?.channel

  const [selectedId, setSelectedId] = useState<string | null>(null)
  const activeId = selectedId ?? shows[0]?.id ?? null
  const detailQuery = useTvShow(activeId)
  const detail = detailQuery.data
  const show = detail?.show
  const items = detail?.items ?? []

  const [creating, setCreating] = useState(false)
  const [newTitle, setNewTitle] = useState('')
  const [creatingBusy, setCreatingBusy] = useState(false)
  const [picker, setPicker] = useState<'video' | 'image' | null>(null)
  const [adding, setAdding] = useState(false)
  const [reordering, setReordering] = useState(false)
  const [channelBusy, setChannelBusy] = useState<string | null>(null)
  const [previewItem, setPreviewItem] = useState<TvShowItem | null>(null)

  const titleRef = useRef<HTMLInputElement>(null)
  const [titleDraft, setTitleDraft] = useState('')
  const [opacityDraft, setOpacityDraft] = useState<number | null>(null)
  const [sizeDraft, setSizeDraft] = useState<number | null>(null)
  const [xDraft, setXDraft] = useState<number | null>(null)
  const [yDraft, setYDraft] = useState<number | null>(null)

  useEffect(() => {
    if (document.activeElement !== titleRef.current) setTitleDraft(show?.title ?? '')
  }, [show?.title, show?.id])

  const opacityValue = opacityDraft ?? show?.settings.logo_opacity ?? 0.7
  const sizeValue = sizeDraft ?? show?.settings.logo_size ?? 10
  const xValue = xDraft ?? show?.settings.logo_x ?? 95
  const yValue = yDraft ?? show?.settings.logo_y ?? 95

  const reportError = (error: unknown, title: string) => {
    toast({
      title,
      description: error instanceof Error ? error.message : String(error),
      tone: 'error',
    })
  }

  const refreshShow = async (id: string) => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: queryKeys.tvShow(id) }),
      queryClient.invalidateQueries({ queryKey: queryKeys.tvShows }),
    ])
  }

  const refreshChannel = async () => {
    await queryClient.invalidateQueries({ queryKey: queryKeys.tvChannel })
    await queryClient.invalidateQueries({ queryKey: queryKeys.tvShows })
    if (activeId) await queryClient.invalidateQueries({ queryKey: queryKeys.tvShow(activeId) })
  }

  const runChannelAction = async (
    key: string,
    path: string,
    body: unknown,
    successTitle: string,
  ) => {
    setChannelBusy(key)
    try {
      const response = await apiPost<TvChannelResponse>(path, body)
      if (response.channel) queryClient.setQueryData(queryKeys.tvChannel, response)
      await refreshChannel()
      toast({ title: successTitle, tone: 'success' })
    } catch (error) {
      reportError(error, 'Channel action failed')
    } finally {
      setChannelBusy(null)
    }
  }

  const startChannel = () => {
    if (!show || show.role !== 'normal' || items.length === 0) return
    void runChannelAction(
      'start',
      '/tv/channel/start',
      { show_id: show.id },
      'Channel started',
    )
  }

  const continueChannel = () => {
    void runChannelAction('continue', '/tv/channel/continue', undefined, 'Channel continued')
  }

  const togglePause = () => {
    const resuming = channel?.mode === 'pause'
    void runChannelAction(
      'pause',
      '/tv/channel/pause',
      undefined,
      resuming ? 'Channel resumed' : 'Channel paused',
    )
  }

  const toggleFault = () => {
    const resuming = channel?.mode === 'fault'
    void runChannelAction(
      'fault',
      '/tv/channel/fault',
      undefined,
      resuming ? 'Channel resumed' : 'Channel fault',
    )
  }

  const stopChannel = () => {
    void runChannelAction('stop', '/tv/channel/stop', undefined, 'Channel stopped')
  }

  const saveRole = async (role: TvShowRole) => {
    if (!show) return
    try {
      await apiPatch(`/tv/shows/${show.id}`, { role })
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.tvShows }),
        queryClient.invalidateQueries({ queryKey: queryKeys.tvShow(show.id) }),
        queryClient.invalidateQueries({ queryKey: queryKeys.tvChannel }),
      ])
    } catch (error) {
      reportError(error, 'Could not save role')
    }
  }

  const createShow = async () => {
    const title = newTitle.trim() || 'Untitled TV Show'
    setCreatingBusy(true)
    try {
      const response = await apiPost<{ show: TvShowSummary }>('/tv/shows', { title })
      setNewTitle('')
      setCreating(false)
      await queryClient.invalidateQueries({ queryKey: queryKeys.tvShows })
      if (response.show?.id) setSelectedId(response.show.id)
      toast({ title: 'Show created', tone: 'success' })
    } catch (error) {
      reportError(error, 'Could not create show')
    } finally {
      setCreatingBusy(false)
    }
  }

  const deleteShow = async (target: TvShowSummary) => {
    const confirmed = await confirmAction({
      title: `Delete "${target.title}"?`,
      description: 'This removes the show and all of its clips.',
      confirmLabel: 'Delete',
      tone: 'danger',
    })
    if (!confirmed) return
    try {
      await apiDelete(`/tv/shows/${target.id}`)
      if (selectedId === target.id) setSelectedId(null)
      queryClient.removeQueries({ queryKey: queryKeys.tvShow(target.id) })
      await queryClient.invalidateQueries({ queryKey: queryKeys.tvShows })
      toast({ title: 'Show deleted', tone: 'success' })
    } catch (error) {
      reportError(error, 'Could not delete show')
    }
  }

  const saveTitle = async () => {
    if (!show) return
    const next = titleDraft.trim()
    if (!next || next === show.title) {
      setTitleDraft(show.title)
      return
    }
    try {
      await apiPatch(`/tv/shows/${show.id}`, { title: next })
      await refreshShow(show.id)
    } catch (error) {
      reportError(error, 'Could not save title')
      setTitleDraft(show.title)
    }
  }

  const saveSettings = async (updates: Partial<TvShowSettings>) => {
    if (!show) return
    try {
      await apiPatch(`/tv/shows/${show.id}`, { settings: updates })
      await refreshShow(show.id)
    } catch (error) {
      reportError(error, 'Could not save settings')
    }
  }

  const persistOpacity = async (value: number) => {
    if (!show) return
    const clamped = Math.max(0, Math.min(1, value))
    if (Math.abs(clamped - show.settings.logo_opacity) < 0.001) {
      setOpacityDraft(null)
      return
    }
    const saved = Number(clamped.toFixed(3))
    await saveSettings({ logo_opacity: saved })
    setOpacityDraft((current) =>
      current !== null && Math.abs(current - saved) < 0.001 ? null : current,
    )
  }

  const persistSize = async (value: number) => {
    if (!show) return
    const clamped = Math.max(1, Math.min(100, value))
    if (Math.abs(clamped - show.settings.logo_size) < 0.001) {
      setSizeDraft(null)
      return
    }
    await saveSettings({ logo_size: clamped })
    setSizeDraft((current) =>
      current !== null && Math.abs(current - clamped) < 0.001 ? null : current,
    )
  }

  const persistX = async (value: number) => {
    if (!show) return
    const clamped = Math.max(-25, Math.min(125, value))
    const current = show.settings.logo_x ?? 95
    if (Math.abs(clamped - current) < 0.001) {
      setXDraft(null)
      return
    }
    await saveSettings({ logo_x: clamped })
    setXDraft((current) =>
      current !== null && Math.abs(current - clamped) < 0.001 ? null : current,
    )
  }

  const persistY = async (value: number) => {
    if (!show) return
    const clamped = Math.max(-25, Math.min(125, value))
    const current = show.settings.logo_y ?? 95
    if (Math.abs(clamped - current) < 0.001) {
      setYDraft(null)
      return
    }
    await saveSettings({ logo_y: clamped })
    setYDraft((current) =>
      current !== null && Math.abs(current - clamped) < 0.001 ? null : current,
    )
  }

  const openStream = () => {
    const url = streamPageUrl()
    const win = window.open(url, 'pulse-tv-stream', 'popup,width=1280,height=720')
    if (!win) {
      toast({
        title: 'Could not open stream',
        description: `Allow pop-ups or open ${url}`,
        tone: 'error',
      })
      return
    }
    win.opener = null
  }

  const copyStreamUrl = async () => {
    const url = streamPageUrl()
    try {
      if (!navigator.clipboard) throw new Error('Clipboard unavailable')
      await navigator.clipboard.writeText(url)
      toast({ title: 'OBS URL copied', description: url, tone: 'success' })
    } catch {
      window.prompt('Copy this URL into OBS', url)
    }
  }

  const copyHlsUrl = async () => {
    const hlsPath = channel?.hls_url?.trim()
    if (!hlsPath) return
    const url = new URL(mediaUrl(hlsPath), window.location.origin).toString()
    try {
      if (!navigator.clipboard) throw new Error('Clipboard unavailable')
      await navigator.clipboard.writeText(url)
      toast({ title: 'HLS URL copied', description: url, tone: 'success' })
    } catch {
      window.prompt('Copy this HLS URL', url)
    }
  }

  const addItems = async (assets: Asset[]) => {
    if (!show || assets.length === 0) return
    setAdding(true)
    try {
      await apiPost(`/tv/shows/${show.id}/items`, {
        asset_ids: assets.map((asset) => asset.id),
      })
      await refreshShow(show.id)
      toast({
        title: `Added ${assets.length} ${assets.length === 1 ? 'clip' : 'clips'}`,
        tone: 'success',
      })
    } catch (error) {
      reportError(error, 'Could not add videos')
    } finally {
      setAdding(false)
    }
  }

  const chooseLogo = async (assets: Asset[]) => {
    const asset = assets[0]
    if (!asset) return
    await saveSettings({
      logo_asset_id: asset.id,
      logo_filename: asset.filename,
      logo_enabled: true,
    })
  }

  const removeLogo = () => {
    void saveSettings({ logo_asset_id: '', logo_filename: '', logo_enabled: false })
  }

  const removeItem = async (item: TvShowItem) => {
    const confirmed = await confirmAction({
      title: 'Remove this clip?',
      description: item.name || item.filename || 'The clip will be removed from the show.',
      confirmLabel: 'Remove',
      tone: 'danger',
    })
    if (!confirmed || !show) return
    try {
      await apiDelete(`/tv/items/${item.id}`)
      await refreshShow(show.id)
    } catch (error) {
      reportError(error, 'Could not remove clip')
    }
  }

  const saveCaptions = async (
    itemId: string,
    captions: {
      start_caption: string
      start_subcaption: string
      end_caption: string
      end_subcaption: string
    },
  ) => {
    if (!show) return
    try {
      await apiPatch(`/tv/items/${itemId}`, captions)
      await queryClient.invalidateQueries({ queryKey: queryKeys.tvShow(show.id) })
    } catch (error) {
      reportError(error, 'Could not save captions')
    }
  }

  const moveItem = async (
    itemId: string,
    direction: -1 | 1 | 'top' | 'bottom',
  ) => {
    if (!show || !detail || reordering) return
    const index = detail.items.findIndex((item) => item.id === itemId)
    const target =
      direction === 'top'
        ? 0
        : direction === 'bottom'
          ? detail.items.length - 1
          : index + direction
    if (index < 0 || target < 0 || target >= detail.items.length || target === index)
      return

    const next = [...detail.items]
    const [moved] = next.splice(index, 1)
    next.splice(target, 0, moved)
    const renumbered = next.map((item, position) => ({
      ...item,
      item_number: position + 1,
    }))

    queryClient.setQueryData<TvShowDetail>(queryKeys.tvShow(show.id), {
      ...detail,
      items: renumbered,
    })
    setReordering(true)
    try {
      await apiPost(`/tv/shows/${show.id}/reorder`, {
        item_ids: renumbered.map((item) => item.id),
      })
      await refreshShow(show.id)
    } catch (error) {
      reportError(error, 'Could not reorder clips')
      await queryClient.invalidateQueries({ queryKey: queryKeys.tvShow(show.id) })
    } finally {
      setReordering(false)
    }
  }

  const logoFilename = show?.settings.logo_filename ?? ''
  const logoPreviewFilename = show?.settings.logo_transparent_filename || logoFilename

  const channelMode = channel?.mode ?? 'off_air'
  const channelLoading = channelQuery.isLoading && !channel
  const statusText = !channel
    ? channelLoading
      ? 'Connecting…'
      : 'Off Air'
    : channelMode === 'normal'
      ? channel.show
        ? `On Air · ${channel.show.title}`
        : 'On Air'
      : channelMode === 'pause'
        ? 'Paused'
        : channelMode === 'fault'
          ? 'Fault'
          : 'Off Air'
  const statusTone: 'default' | 'success' | 'warning' | 'danger' =
    channelMode === 'normal'
      ? 'success'
      : channelMode === 'pause'
        ? 'warning'
        : channelMode === 'fault'
          ? 'danger'
          : 'default'
  const pauseActive = channelMode === 'pause'
  const faultActive = channelMode === 'fault'
  const canStart = Boolean(show && show.role === 'normal' && items.length > 0 && !channelBusy)
  const canContinue = Boolean(channel?.resume_available && !channelBusy)
  const canPause = Boolean(
    channel && channelMode !== 'off_air' && (pauseActive || channel.pause_show_id) && !channelBusy,
  )
  const canFault = Boolean(
    channel && channelMode !== 'off_air' && (faultActive || channel.fault_show_id) && !channelBusy,
  )
  const canStop = Boolean(channel && channelMode !== 'off_air' && !channelBusy)

  return (
    <PageContainer>
      <PageHeader
        eyebrow="TV Mode"
        title="Continuous show builder"
        description="Build a looping playlist of full-length videos, add a logo and captions, then launch a full-screen stream."
        actions={
          <>
            <Button
              variant="soft"
              icon={<Plus className="size-4" />}
              onClick={() => setCreating(true)}
            >
              New show
            </Button>
            <Button
              variant="primary"
              icon={<Film className="size-4" />}
              disabled={!activeId || adding}
              onClick={() => setPicker('video')}
            >
              Add videos
            </Button>
          </>
        }
      />

      <div className="mt-6 grid gap-4 lg:grid-cols-[300px_minmax(0,1fr)]">
        <aside className="space-y-3 self-start rounded-2xl border border-line bg-surface/60 p-3 lg:sticky lg:top-8">
          <div className="flex items-center justify-between px-1">
            <h2 className="text-[10px] font-semibold uppercase tracking-[0.16em] text-text-3">
              Shows
            </h2>
            <span className="text-[10px] text-text-3">{shows.length}</span>
          </div>

          {creating ? (
            <div className="space-y-2 rounded-xl border border-line bg-surface/60 p-3">
              <Input
                autoFocus
                value={newTitle}
                placeholder="Show title"
                onChange={(event) => setNewTitle(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter') void createShow()
                  if (event.key === 'Escape') {
                    setCreating(false)
                    setNewTitle('')
                  }
                }}
                className="h-9"
              />
              <div className="flex items-center gap-2">
                <Button
                  size="sm"
                  variant="primary"
                  busy={creatingBusy}
                  onClick={() => void createShow()}
                >
                  Create
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => {
                    setCreating(false)
                    setNewTitle('')
                  }}
                >
                  Cancel
                </Button>
              </div>
            </div>
          ) : null}

          {showsQuery.isLoading ? (
            <div className="grid place-items-center py-8">
              <Spinner />
            </div>
          ) : showsQuery.isError ? (
            <div className="rounded-xl border border-danger/20 bg-danger-soft p-3 text-[11px] text-danger">
              <p>Could not load shows.</p>
              <button
                type="button"
                onClick={() => void showsQuery.refetch()}
                className="mt-2 font-medium text-lime hover:underline"
              >
                Retry
              </button>
            </div>
          ) : shows.length === 0 ? (
            <div className="rounded-xl border border-dashed border-line p-4 text-center">
              <p className="text-[11px] text-text-2">No shows yet.</p>
              <Button
                size="sm"
                variant="soft"
                className="mt-2"
                icon={<Plus className="size-3.5" />}
                onClick={() => setCreating(true)}
              >
                New show
              </Button>
            </div>
          ) : (
            <div className="space-y-1.5">
              {shows.map((item) => (
                <div
                  key={item.id}
                  className={cn(
                    'group flex items-stretch gap-1 rounded-xl border transition',
                    activeId === item.id
                      ? 'border-lime/50 bg-lime-soft'
                      : 'border-line bg-surface/60 hover:border-line-strong',
                  )}
                >
                  <button
                    type="button"
                    onClick={() => setSelectedId(item.id)}
                    className="min-w-0 flex-1 px-3 py-2.5 text-left"
                  >
                    <div className="flex min-w-0 items-center gap-1.5">
                      <p className="line-clamp-1 min-w-0 text-sm font-medium text-text">
                        {item.title}
                      </p>
                      <Badge tone={roleTone(item.role)} className="shrink-0">
                        {roleLabel(item.role)}
                      </Badge>
                    </div>
                    <p className="mt-1 flex items-center gap-2 text-[10px] text-text-3">
                      <span>
                        {item.item_count} {item.item_count === 1 ? 'clip' : 'clips'}
                      </span>
                      {item.total_duration > 0 ? (
                        <span>{formatDuration(item.total_duration)}</span>
                      ) : null}
                    </p>
                  </button>
                  <div className="flex items-center pr-1.5">
                    <IconButton
                      aria-label={`Delete ${item.title}`}
                      onClick={() => void deleteShow(item)}
                      className="size-7 text-text-3 opacity-100 transition hover:text-danger md:opacity-0 md:group-hover:opacity-100"
                    >
                      <Trash2 className="size-3.5" />
                    </IconButton>
                  </div>
                </div>
              ))}
            </div>
          )}
        </aside>

        <div className="min-w-0 space-y-4">
          <section className="space-y-4 rounded-2xl border border-line bg-surface/60 p-4 md:p-5">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="flex items-center gap-2.5">
                <Radio
                  className={cn(
                    'size-4',
                    channelMode === 'normal'
                      ? 'text-lime'
                      : channelMode === 'pause'
                        ? 'text-warning'
                        : channelMode === 'fault'
                          ? 'text-danger'
                          : 'text-text-3',
                  )}
                />
                <div>
                  <h2 className="text-sm font-medium text-text">PULSE TV Channel</h2>
                  <p className="mt-0.5 text-[11px] text-text-2">{statusText}</p>
                </div>
              </div>
              <Badge tone={statusTone}>{statusText}</Badge>
            </div>

            <div className="rounded-xl border border-line bg-black/20 px-3 py-2 text-[11px] text-text-2">
              {channel?.item ? (
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <span className="line-clamp-1 min-w-0 font-medium text-text">
                    {channel.item.name || channel.item.filename}
                  </span>
                  <span className="text-text-3">
                    {formatDuration(channel.offset_seconds) || '0s'} /{' '}
                    {formatDuration(channel.item.duration) || '0s'}
                  </span>
                </div>
              ) : (
                <span className="text-text-3">
                  {channel ? 'Nothing on air' : 'Connecting…'}
                </span>
              )}
            </div>

            <div className="flex flex-wrap gap-2">
              <Button
                size="sm"
                variant="primary"
                icon={<Play className="size-3.5" />}
                busy={channelBusy === 'start'}
                disabled={!canStart}
                onClick={startChannel}
              >
                Start from beginning
              </Button>
              <Button
                size="sm"
                variant="outline"
                icon={<Play className="size-3.5" />}
                busy={channelBusy === 'continue'}
                disabled={!canContinue}
                onClick={continueChannel}
              >
                Continue
              </Button>
              <Button
                size="sm"
                variant="outline"
                icon={
                  pauseActive ? <Play className="size-3.5" /> : <Pause className="size-3.5" />
                }
                busy={channelBusy === 'pause'}
                disabled={!canPause}
                onClick={togglePause}
              >
                {pauseActive ? 'Resume' : 'Pause'}
              </Button>
              <Button
                size="sm"
                variant="outline"
                icon={<TriangleAlert className="size-3.5" />}
                busy={channelBusy === 'fault'}
                disabled={!canFault}
                onClick={toggleFault}
              >
                {faultActive ? 'Resume' : 'Fault'}
              </Button>
              <Button
                size="sm"
                variant="danger"
                icon={<Square className="size-3.5" />}
                busy={channelBusy === 'stop'}
                disabled={!canStop}
                onClick={stopChannel}
              >
                Stop
              </Button>
              <Button
                size="sm"
                variant="outline"
                icon={<MonitorPlay className="size-3.5" />}
                onClick={openStream}
              >
                Open Stream
              </Button>
              <Button
                size="sm"
                variant="outline"
                icon={<Link2 className="size-3.5" />}
                onClick={() => void copyStreamUrl()}
              >
                Copy OBS URL
              </Button>
              <Button
                size="sm"
                variant="outline"
                icon={<Link2 className="size-3.5" />}
                disabled={!channel?.hls_url?.trim()}
                onClick={() => void copyHlsUrl()}
              >
                Copy HLS URL
              </Button>
            </div>
          </section>

          {!activeId ? (
            <EmptyState
              icon={<Tv className="size-7" />}
              title="Select a show"
              description="Choose a show from the list or create a new one to start building a playlist."
              action={
                <Button
                  variant="primary"
                  icon={<Plus className="size-4" />}
                  onClick={() => setCreating(true)}
                >
                  New show
                </Button>
              }
            />
          ) : detailQuery.isLoading ? (
            <div className="grid min-h-[240px] place-items-center rounded-2xl border border-line bg-surface/60">
              <Spinner className="size-5" />
            </div>
          ) : detailQuery.isError || !show ? (
            <EmptyState
              icon={<Tv className="size-7" />}
              title="Could not load this show"
              description="The show may have been deleted or the server is unavailable."
              action={
                <Button variant="outline" onClick={() => void detailQuery.refetch()}>
                  Retry
                </Button>
              }
            />
          ) : (
            <>
              <section className="space-y-4 rounded-2xl border border-line bg-surface/60 p-4 md:p-5">
                <div className="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
                  <div className="min-w-0 flex-1">
                    <Input
                      ref={titleRef}
                      value={titleDraft}
                      placeholder="Show title"
                      onChange={(event) => setTitleDraft(event.target.value)}
                      onBlur={() => void saveTitle()}
                      onKeyDown={(event) => {
                        if (event.key === 'Enter') event.currentTarget.blur()
                      }}
                      className="h-11 border-transparent bg-transparent px-0 text-lg font-semibold focus:border-transparent md:text-xl"
                    />
                    <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-text-2">
                      <span>
                        {show.item_count} {show.item_count === 1 ? 'clip' : 'clips'}
                      </span>
                      <span>{formatDuration(show.total_duration) || '0s'} total</span>
                      <span className="text-text-3">rev {show.revision}</span>
                    </p>
                  </div>
                </div>
              </section>

              <section className="rounded-2xl border border-line bg-surface/60 p-4 md:p-5">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <h2 className="text-sm font-medium text-text">Show settings</h2>
                    <p className="mt-0.5 text-[11px] text-text-2">
                      Changes to the logo, position, opacity, size and loop apply live.
                      Clip order and captions apply at the next clip boundary.
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center gap-4">
                    <div className="flex items-center gap-2">
                      <span className="text-[11px] font-medium text-text-2">Role</span>
                      <Select
                        value={show.role ?? 'normal'}
                        aria-label="Show role"
                        className="w-28"
                        onChange={(event) => void saveRole(event.target.value as TvShowRole)}
                      >
                        <option value="normal">Normal</option>
                        <option value="pause">Pause</option>
                        <option value="fault">Fault</option>
                      </Select>
                    </div>
                    <div className="flex items-center gap-2">
                      <Repeat className="size-3.5 text-text-3" />
                      <span className="text-[11px] font-medium text-text-2">Loop</span>
                      <Toggle
                        checked={show.settings.loop}
                        label="Loop show"
                        onChange={() => void saveSettings({ loop: !show.settings.loop })}
                      />
                    </div>
                  </div>
                </div>

                <div className="mt-5 grid gap-6 md:grid-cols-2">
                  <div className="space-y-3">
                    <div className="flex items-center justify-between gap-2">
                      <h3 className="text-[10px] font-semibold uppercase tracking-[0.14em] text-text-3">
                        Logo
                      </h3>
                      {logoFilename ? (
                        <div className="flex items-center gap-2">
                          <span className="text-[11px] text-text-2">Show logo</span>
                          <Toggle
                            checked={show.settings.logo_enabled}
                            label="Show logo"
                            onChange={() =>
                              void saveSettings({
                                logo_enabled: !show.settings.logo_enabled,
                              })
                            }
                          />
                        </div>
                      ) : null}
                    </div>
                    <div className="flex items-center gap-3">
                      <div className="grid h-16 w-24 shrink-0 place-items-center overflow-hidden rounded-xl border border-line bg-black/40">
                        {logoFilename ? (
                          <img
                            src={mediaUrl(`/images/${logoPreviewFilename}`)}
                            alt="Show logo"
                            style={{ mixBlendMode: 'screen' }}
                            className="max-h-full max-w-full object-contain"
                          />
                        ) : (
                          <ImageIcon className="size-5 text-text-3" />
                        )}
                      </div>
                      <div className="flex flex-wrap gap-2">
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => setPicker('image')}
                        >
                          Choose logo
                        </Button>
                        {logoFilename ? (
                          <Button size="sm" variant="ghost" onClick={removeLogo}>
                            Remove
                          </Button>
                        ) : null}
                      </div>
                    </div>
                  </div>

                  <div className="space-y-4">
                    <RangeControl
                      label="Opacity"
                      min={0}
                      max={100}
                      value={Math.round(opacityValue * 100)}
                      display={`${Math.round(opacityValue * 100)}%`}
                      onChange={(value) => setOpacityDraft(value / 100)}
                      onCommit={(value) => void persistOpacity(value / 100)}
                    />
                    <div className="grid grid-cols-2 gap-4">
                      <RangeControl
                        label="X position"
                        min={-25}
                        max={125}
                        value={Math.round(xValue)}
                        display={`${Math.round(xValue)}%`}
                        onChange={(value) => setXDraft(value)}
                        onCommit={(value) => void persistX(value)}
                      />
                      <RangeControl
                        label="Y position"
                        min={-25}
                        max={125}
                        value={Math.round(yValue)}
                        display={`${Math.round(yValue)}%`}
                        onChange={(value) => setYDraft(value)}
                        onCommit={(value) => void persistY(value)}
                      />
                    </div>
                    <RangeControl
                      label="Size"
                      min={1}
                      max={100}
                      value={Math.round(sizeValue)}
                      display={`${Math.round(sizeValue)}%`}
                      onChange={(value) => setSizeDraft(value)}
                      onCommit={(value) => void persistSize(value)}
                    />
                  </div>
                </div>
              </section>

              <section className="rounded-2xl border border-line bg-surface/60 p-4 md:p-5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h2 className="text-sm font-medium text-text">Playlist</h2>
                    <p className="mt-0.5 text-[11px] text-text-2">
                      {items.length} {items.length === 1 ? 'clip' : 'clips'} in order
                    </p>
                  </div>
                  <Button
                    size="sm"
                    variant="outline"
                    icon={<Film className="size-3.5" />}
                    busy={adding}
                    disabled={adding}
                    onClick={() => setPicker('video')}
                  >
                    Add videos
                  </Button>
                </div>

                <div className="mt-4 space-y-2">
                  {items.length === 0 ? (
                    <EmptyState
                      icon={<Film className="size-6" />}
                      title="No clips yet"
                      description="Add videos from your library to start building this show."
                      action={
                        <Button
                          size="sm"
                          variant="primary"
                          icon={<Plus className="size-3.5" />}
                          onClick={() => setPicker('video')}
                        >
                          Add videos
                        </Button>
                      }
                    />
                  ) : (
                    items.map((item, index) => (
                      <TvItemCard
                        key={item.id}
                        item={item}
                        index={index}
                        total={items.length}
                        moving={reordering}
                        onMove={(itemId, direction) => void moveItem(itemId, direction)}
                        onRemove={(target) => void removeItem(target)}
                        onSaveCaptions={(itemId, captions) =>
                          void saveCaptions(itemId, captions)
                        }
                        onPreview={setPreviewItem}
                      />
                    ))
                  )}
                </div>
              </section>
            </>
          )}
        </div>
      </div>

      <TvAssetPickerDialog
        key={picker ?? 'closed'}
        open={picker !== null}
        mode={picker === 'image' ? 'image' : 'video'}
        taggedOnly
        onOpenChange={(open) => {
          if (!open) setPicker(null)
        }}
        onSelect={(assets) => {
          if (picker === 'image') void chooseLogo(assets)
          else void addItems(assets)
        }}
      />

      <Dialog
        open={previewItem !== null}
        onOpenChange={(open) => {
          if (!open) setPreviewItem(null)
        }}
      >
        {previewItem ? (
          <DialogContent
            className="max-w-5xl"
            title={previewItem.name || previewItem.filename || 'Clip preview'}
            description="Preview this show segment."
          >
            <video
              key={previewItem.id}
              src={mediaUrl(`/videos/${previewItem.filename}`)}
              controls
              autoPlay
              playsInline
              className="aspect-video w-full rounded-xl bg-black object-contain"
            />
          </DialogContent>
        ) : null}
      </Dialog>
    </PageContainer>
  )
}
