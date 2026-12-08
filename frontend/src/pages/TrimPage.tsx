import { useEffect, useMemo, useRef, useState } from 'react'
import { ArrowRight, Film, Scissors } from 'lucide-react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { queryKeys, useHistory } from '../lib/queries'
import { apiPost, mediaUrl } from '../lib/api'
import { PageContainer } from '../components/shell/PageContainer'
import { PageHeader } from '../components/shell/PageHeader'
import { Badge, Button, EmptyState, Spinner } from '../components/ui'
import {
  cn,
  formatDuration,
  formatSegmentTimecode,
  titleFromPrompt,
} from '../lib/utils'
import { useUiStore } from '../stores/ui'
import type { Asset } from '../types'

type TrimMode = 'start' | 'end' | 'section'

interface TrimRange {
  start_frame: number
  end_frame: number
}

interface TrimInfo {
  fps: number
  frame_count: number
  duration?: number
  width?: number
  height?: number
}

interface TrimInfoResponse {
  success: boolean
  error?: string
  fps?: number
  frame_count?: number
  duration?: number
  width?: number
  height?: number
}

interface TrimPreviewResponse {
  success: boolean
  error?: string
  url?: string
  filename?: string
  duration?: number
}

interface TrimSaveResponse {
  success: boolean
  error?: string
  asset?: Asset
  id?: string
  filename?: string
  duration?: number
}

const modeLabels: Record<TrimMode, string> = {
  start: 'Trim Start',
  end: 'Trim End',
  section: 'Remove Section',
}

export function TrimPage() {
  const history = useHistory()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [searchParams] = useSearchParams()
  const requestedVideoId = searchParams.get('video')
  const inspectorId = useUiStore((s) => s.inspectorId)
  const openInspector = useUiStore((s) => s.openInspector)
  const toast = useUiStore((s) => s.toast)
  const videoId = requestedVideoId || inspectorId

  const video = useMemo(() => {
    if (!videoId) return null
    return (
      (history.data ?? []).find(
        (asset) =>
          asset.id === videoId &&
          (asset.type === 'video' || asset.filename?.toLowerCase().endsWith('.mp4')),
      ) ?? null
    )
  }, [history.data, videoId])

  const [info, setInfo] = useState<TrimInfo | null>(null)
  const [loading, setLoading] = useState(false)
  const [mode, setMode] = useState<TrimMode>('start')
  const [startFrame, setStartFrame] = useState(0)
  const [endFrame, setEndFrame] = useState(0)
  const [cutStart, setCutStart] = useState(0)
  const [cutEnd, setCutEnd] = useState(0)
  const [currentFrame, setCurrentFrame] = useState(0)
  const [previewUrl, setPreviewUrl] = useState<string | null>(null)
  const [previewDuration, setPreviewDuration] = useState<number | null>(null)
  const [previewing, setPreviewing] = useState(false)
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState<{ id?: string; filename?: string; duration: number } | null>(
    null,
  )
  const sourceRef = useRef<HTMLVideoElement>(null)

  const activeVideoId = video?.id ?? null
  const fps = info?.fps ?? 24
  const frameCount = info?.frame_count ?? 0

  useEffect(() => {
    if (!activeVideoId) {
      setInfo(null)
      setLoading(false)
      return
    }
    let cancelled = false
    setLoading(true)
    setInfo(null)
    setPreviewUrl(null)
    setPreviewDuration(null)
    setSaved(null)
    setCurrentFrame(0)
    void (async () => {
      try {
        const result = await apiPost<TrimInfoResponse>('/video-trim/info', {
          asset_id: activeVideoId,
        })
        if (cancelled) return
        if (!result.success) throw new Error(result.error || 'Could not inspect video')
        const count = Math.max(1, Math.round(result.frame_count ?? 0))
        setInfo({
          fps: result.fps && result.fps > 0 ? result.fps : 24,
          frame_count: count,
          duration: result.duration,
          width: result.width,
          height: result.height,
        })
        setStartFrame((prev) => Math.min(Math.max(0, prev), Math.max(0, count - 1)))
        setEndFrame((prev) => (prev > 0 ? Math.min(prev, count) : count))
        setCutStart(0)
        setCutEnd(0)
      } catch (error) {
        if (cancelled) return
        toast({
          title: 'Could not inspect video',
          description: error instanceof Error ? error.message : undefined,
          tone: 'error',
        })
      } finally {
        if (!cancelled) setLoading(false)
      }
    })()
    return () => {
      cancelled = true
    }
  }, [activeVideoId, toast])

  useEffect(() => {
    setPreviewUrl(null)
    setPreviewDuration(null)
  }, [mode, startFrame, endFrame, cutStart, cutEnd])

  const clampFrame = (value: number) => Math.min(frameCount, Math.max(0, Math.round(value)))

  const seekToFrame = (frame: number) => {
    const next = clampFrame(frame)
    setCurrentFrame(next)
    const element = sourceRef.current
    if (element && fps > 0) element.currentTime = next / fps
  }

  const syncPlayhead = () => {
    const element = sourceRef.current
    if (!element || !info) return
    setCurrentFrame(clampFrame(element.currentTime * info.fps))
  }

  const ranges = useMemo<TrimRange[]>(() => {
    if (!frameCount) return []
    if (mode === 'start') {
      return [{ start_frame: startFrame, end_frame: frameCount }].filter(
        (range) => range.end_frame > range.start_frame,
      )
    }
    if (mode === 'end') {
      return [{ start_frame: 0, end_frame: endFrame }].filter(
        (range) => range.end_frame > range.start_frame,
      )
    }
    return [
      { start_frame: 0, end_frame: cutStart },
      { start_frame: cutEnd, end_frame: frameCount },
    ].filter((range) => range.end_frame > range.start_frame)
  }, [mode, frameCount, startFrame, endFrame, cutStart, cutEnd])

  const keptFrames = ranges.reduce((sum, range) => sum + (range.end_frame - range.start_frame), 0)
  const keptDuration = fps > 0 ? keptFrames / fps : 0

  const generatePreview = async () => {
    if (!video || !ranges.length || previewing) return
    setPreviewing(true)
    try {
      const result = await apiPost<TrimPreviewResponse>('/video-trim/preview', {
        asset_id: video.id,
        ranges,
        mode,
      })
      if (!result.success) throw new Error(result.error || 'Could not generate preview')
      const url = result.url || (result.filename ? `/videos/${result.filename}` : '')
      if (!url) throw new Error('Preview did not return a video')
      setPreviewUrl(mediaUrl(url))
      setPreviewDuration(result.duration ?? keptDuration)
    } catch (error) {
      toast({
        title: 'Could not generate preview',
        description: error instanceof Error ? error.message : undefined,
        tone: 'error',
      })
    } finally {
      setPreviewing(false)
    }
  }

  const saveTrim = async () => {
    if (!video || !ranges.length || saving) return
    setSaving(true)
    try {
      const result = await apiPost<TrimSaveResponse>('/video-trim/save', {
        asset_id: video.id,
        ranges,
        mode,
      })
      if (!result.success) throw new Error(result.error || 'Could not save trim')
      const duration = result.asset?.duration ?? result.duration ?? keptDuration
      setSaved({
        id: result.asset?.id ?? result.id,
        filename: result.asset?.filename ?? result.filename,
        duration,
      })
      void queryClient.invalidateQueries({ queryKey: queryKeys.history })
      toast({ title: 'Trimmed video saved to Library', tone: 'success' })
    } catch (error) {
      toast({
        title: 'Could not save trim',
        description: error instanceof Error ? error.message : undefined,
        tone: 'error',
      })
    } finally {
      setSaving(false)
    }
  }

  const openSaved = () => {
    if (saved?.id) openInspector(saved.id)
    navigate('/library')
  }

  const busy = loading || previewing || saving

  if (!video) {
    return (
      <PageContainer>
        <PageHeader
          eyebrow="Video trim"
          title="Trim"
          description="Cut a clip down to the frames you want and save it back to the Library."
        />
        <div className="mt-6">
          <EmptyState
            icon={<Scissors className="size-6" />}
            title={history.isLoading ? 'Loading video...' : 'No video selected'}
            description="Open a video in the Library preview, then hit Trim to work on it here."
            action={
              <Button
                variant="primary"
                icon={<Film className="size-3.5" />}
                onClick={() => navigate('/library')}
              >
                Open Library
              </Button>
            }
          />
        </div>
      </PageContainer>
    )
  }

  return (
    <PageContainer>
      <PageHeader
        eyebrow="Video trim"
        title="Trim"
        description="Cut a clip down to the frames you want and save it back to the Library."
        actions={
          <Badge tone="lime" className="max-w-[240px] truncate">
            {titleFromPrompt(video.prompt) || video.filename}
          </Badge>
        }
      />

      <div className="mt-6 grid gap-4 xl:grid-cols-2">
        <section className="min-w-0 space-y-4">
          <div className="rounded-2xl border border-line bg-black p-2">
            <video
              ref={sourceRef}
              key={video.filename}
              src={mediaUrl(`/videos/${video.filename}`)}
              controls
              playsInline
              onTimeUpdate={syncPlayhead}
              onSeeked={syncPlayhead}
              className="max-h-[52dvh] w-full rounded-xl object-contain"
            />
          </div>

          {loading ? (
            <div className="grid place-items-center rounded-2xl border border-line bg-white/[0.02] py-16">
              <Spinner className="size-6" />
            </div>
          ) : info ? (
            <div className="space-y-4 rounded-2xl border border-line bg-white/[0.02] p-4">
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone="lime">{formatSegmentTimecode(currentFrame, fps)}</Badge>
                <span className="text-[10px] text-text-3">
                  frame {currentFrame} / {frameCount}
                </span>
                {info.width && info.height ? (
                  <Badge>
                    {info.width} × {info.height}
                  </Badge>
                ) : null}
                <Badge>{Math.round(fps)} fps</Badge>
                {info.duration ? <Badge>{formatDuration(info.duration)}</Badge> : null}
                <div className="ml-auto flex items-center gap-1">
                  <Button size="sm" variant="outline" disabled={busy} onClick={() => seekToFrame(currentFrame - 10)}>
                    -10
                  </Button>
                  <Button size="sm" variant="outline" disabled={busy} onClick={() => seekToFrame(currentFrame - 1)}>
                    -1
                  </Button>
                  <Button size="sm" variant="outline" disabled={busy} onClick={() => seekToFrame(currentFrame + 1)}>
                    +1
                  </Button>
                  <Button size="sm" variant="outline" disabled={busy} onClick={() => seekToFrame(currentFrame + 10)}>
                    +10
                  </Button>
                </div>
              </div>

              <TimelineBar frameCount={frameCount} ranges={ranges} currentFrame={currentFrame} />

              <div className="grid grid-cols-3 gap-1 rounded-xl border border-line bg-white/[0.03] p-1">
                {(Object.keys(modeLabels) as TrimMode[]).map((value) => (
                  <button
                    key={value}
                    type="button"
                    onClick={() => setMode(value)}
                    className={cn(
                      'rounded-lg px-2 py-1.5 text-[11px] font-medium transition',
                      mode === value
                        ? 'bg-lime text-bg'
                        : 'text-text-2 hover:bg-white/[0.05] hover:text-text',
                    )}
                  >
                    {modeLabels[value]}
                  </button>
                ))}
              </div>

              {mode === 'start' ? (
                <div className="space-y-2">
                  <FrameSlider
                    label="Start frame"
                    min={0}
                    max={Math.max(0, frameCount - 1)}
                    value={startFrame}
                    fps={fps}
                    onChange={setStartFrame}
                    onUseCurrent={() => setStartFrame(currentFrame)}
                  />
                  <div className="flex flex-wrap items-center justify-between gap-2 text-[10px] text-text-3">
                    <span>Start {formatSegmentTimecode(startFrame, fps)}</span>
                    <span>Duration {formatSegmentTimecode(Math.max(0, frameCount - startFrame), fps)}</span>
                  </div>
                </div>
              ) : mode === 'end' ? (
                <div className="space-y-2">
                  <FrameSlider
                    label="End frame"
                    min={1}
                    max={frameCount}
                    value={endFrame}
                    fps={fps}
                    onChange={setEndFrame}
                    onUseCurrent={() => setEndFrame(currentFrame)}
                  />
                  <div className="flex flex-wrap items-center justify-between gap-2 text-[10px] text-text-3">
                    <span>End {formatSegmentTimecode(endFrame, fps)}</span>
                    <span>Duration {formatSegmentTimecode(endFrame, fps)}</span>
                  </div>
                </div>
              ) : (
                <div className="space-y-3">
                  <FrameSlider
                    label="Cut start"
                    min={0}
                    max={frameCount}
                    value={cutStart}
                    fps={fps}
                    onChange={(value) => setCutStart(Math.min(value, cutEnd))}
                    onUseCurrent={() => setCutStart(Math.min(currentFrame, cutEnd))}
                  />
                  <FrameSlider
                    label="Cut end"
                    min={0}
                    max={frameCount}
                    value={cutEnd}
                    fps={fps}
                    onChange={(value) => setCutEnd(Math.max(value, cutStart))}
                    onUseCurrent={() => setCutEnd(Math.max(currentFrame, cutStart))}
                  />
                  <div className="flex flex-wrap items-center justify-between gap-2 text-[10px] text-text-3">
                    <span>
                      Removing {formatSegmentTimecode(Math.max(0, cutEnd - cutStart), fps)}
                    </span>
                    <span>
                      Duration{' '}
                      {formatSegmentTimecode(
                        Math.max(0, frameCount - (cutEnd - cutStart)),
                        fps,
                      )}
                    </span>
                  </div>
                </div>
              )}
            </div>
          ) : null}
        </section>

        <section className="min-w-0 space-y-4">
          <div className="space-y-3 rounded-2xl border border-line bg-white/[0.02] p-4">
            <div className="flex items-center justify-between gap-2">
              <div>
                <p className="font-display text-sm font-semibold text-text">Preview</p>
                <p className="text-[10px] text-text-3">Render the kept frames before saving.</p>
              </div>
              <Button
                variant="primary"
                size="sm"
                busy={previewing}
                disabled={busy || !ranges.length}
                icon={<Film className="size-3.5" />}
                onClick={() => void generatePreview()}
              >
                Generate preview
              </Button>
            </div>

            {previewUrl ? (
              <>
                <video
                  key={previewUrl}
                  src={previewUrl}
                  controls
                  playsInline
                  className="max-h-[46dvh] w-full rounded-xl bg-black object-contain"
                />
                <div className="flex flex-wrap items-center gap-2">
                  <Badge tone="success">Preview ready</Badge>
                  {previewDuration != null ? (
                    <>
                      <Badge>{formatDuration(previewDuration)}</Badge>
                      <Badge>{formatSegmentTimecode(Math.round(previewDuration * fps), fps)}</Badge>
                    </>
                  ) : null}
                </div>
              </>
            ) : (
              <div className="grid min-h-40 place-items-center rounded-xl border border-dashed border-line bg-black/40 px-4 text-center text-[11px] text-text-3">
                Generate a preview to see the trimmed result.
              </div>
            )}
          </div>

          <div className="space-y-3 rounded-2xl border border-line bg-white/[0.02] p-4">
            <div>
              <p className="font-display text-sm font-semibold text-text">Save</p>
              <p className="text-[10px] text-text-3">Add the trimmed clip to your Library.</p>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <Badge>{formatSegmentTimecode(keptFrames, fps)}</Badge>
              <Badge>{formatSegmentTimecode(Math.round(keptDuration * fps), fps)}</Badge>
              <Badge>{formatDuration(keptDuration)}</Badge>
            </div>

            <Button
              variant="primary"
              className="w-full"
              busy={saving}
              disabled={busy || !ranges.length}
              icon={<Scissors className="size-3.5" />}
              onClick={() => void saveTrim()}
            >
              Save to Library
            </Button>

            {saved ? (
              <div className="rounded-xl border border-lime/20 bg-lime-soft p-3">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge tone="lime">Saved</Badge>
                  <Badge>{formatSegmentTimecode(Math.round(saved.duration * fps), fps)}</Badge>
                  <Badge>{formatDuration(saved.duration)}</Badge>
                </div>
                {saved.filename ? (
                  <p className="mt-2 truncate text-[10px] text-text-3">{saved.filename}</p>
                ) : null}
                <button
                  type="button"
                  onClick={openSaved}
                  className="mt-2 inline-flex items-center gap-1 text-[11px] font-medium text-lime hover:underline"
                >
                  Open Library <ArrowRight className="size-3" />
                </button>
              </div>
            ) : null}
          </div>
        </section>
      </div>
    </PageContainer>
  )
}

function TimelineBar({
  frameCount,
  ranges,
  currentFrame,
}: {
  frameCount: number
  ranges: TrimRange[]
  currentFrame: number
}) {
  const percent = (frame: number) =>
    frameCount > 0 ? Math.min(100, Math.max(0, (frame / frameCount) * 100)) : 0

  return (
    <div className="relative h-3 w-full overflow-hidden rounded-full border border-line bg-danger/20">
      {ranges.map((range, index) => (
        <div
          key={`${range.start_frame}-${range.end_frame}-${index}`}
          className="absolute inset-y-0 bg-lime/70"
          style={{
            left: `${percent(range.start_frame)}%`,
            width: `${percent(range.end_frame) - percent(range.start_frame)}%`,
          }}
        />
      ))}
      <div
        className="absolute inset-y-[-2px] w-0.5 -translate-x-1/2 bg-white shadow"
        style={{ left: `${percent(currentFrame)}%` }}
      />
    </div>
  )
}

function FrameSlider({
  label,
  min,
  max,
  value,
  fps,
  onChange,
  onUseCurrent,
}: {
  label: string
  min: number
  max: number
  value: number
  fps: number
  onChange: (value: number) => void
  onUseCurrent?: () => void
}) {
  return (
    <div className="space-y-1.5">
      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
        <span className="font-medium text-text-2">{label}</span>
        <div className="flex items-center gap-2">
          <span className="font-mono text-text-3">{formatSegmentTimecode(value, fps)}</span>
          {onUseCurrent ? (
            <button
              type="button"
              onClick={onUseCurrent}
              className="text-[10px] font-medium text-lime hover:underline"
            >
              Set current frame
            </button>
          ) : null}
        </div>
      </div>
      <input
        type="range"
        aria-label={label}
        aria-valuetext={formatSegmentTimecode(value, fps)}
        min={min}
        max={max}
        step={1}
        value={value}
        onChange={(event) => onChange(Number(event.target.value))}
        className="w-full accent-lime"
      />
    </div>
  )
}
