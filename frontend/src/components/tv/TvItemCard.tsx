import { useEffect, useRef, useState } from 'react'
import {
  ChevronDown,
  ChevronUp,
  ChevronsDown,
  ChevronsUp,
  Film,
  Play,
  Trash2,
  TriangleAlert,
} from 'lucide-react'
import { mediaUrl } from '../../lib/api'
import { formatDuration } from '../../lib/utils'
import { Badge, IconButton, Input } from '../ui'
import type { TvShowItem } from '../../types'

const CAPTION_MAX_LENGTH = 200

export function TvItemCard({
  item,
  index,
  total,
  moving,
  onMove,
  onRemove,
  onSaveCaptions,
  onPreview,
}: {
  item: TvShowItem
  index: number
  total: number
  moving: boolean
  onMove: (itemId: string, direction: -1 | 1 | 'top' | 'bottom') => void
  onRemove: (item: TvShowItem) => void
  onSaveCaptions: (
    itemId: string,
    captions: {
      start_caption: string
      start_subcaption: string
      end_caption: string
      end_subcaption: string
    },
  ) => void
  onPreview: (item: TvShowItem) => void
}) {
  const [start, setStart] = useState(item.start_caption)
  const [startSub, setStartSub] = useState(item.start_subcaption)
  const [end, setEnd] = useState(item.end_caption)
  const [endSub, setEndSub] = useState(item.end_subcaption)
  const [brokenId, setBrokenId] = useState<string | null>(null)
  const startRef = useRef<HTMLInputElement>(null)
  const startSubRef = useRef<HTMLInputElement>(null)
  const endRef = useRef<HTMLInputElement>(null)
  const endSubRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    if (document.activeElement !== startRef.current) setStart(item.start_caption)
  }, [item.start_caption])

  useEffect(() => {
    if (document.activeElement !== startSubRef.current) setStartSub(item.start_subcaption)
  }, [item.start_subcaption])

  useEffect(() => {
    if (document.activeElement !== endRef.current) setEnd(item.end_caption)
  }, [item.end_caption])

  useEffect(() => {
    if (document.activeElement !== endSubRef.current) setEndSub(item.end_subcaption)
  }, [item.end_subcaption])

  const commitCaptions = () => {
    const nextStart = start.slice(0, CAPTION_MAX_LENGTH)
    const nextStartSub = startSub.slice(0, CAPTION_MAX_LENGTH)
    const nextEnd = end.slice(0, CAPTION_MAX_LENGTH)
    const nextEndSub = endSub.slice(0, CAPTION_MAX_LENGTH)
    if (
      nextStart === item.start_caption &&
      nextStartSub === item.start_subcaption &&
      nextEnd === item.end_caption &&
      nextEndSub === item.end_subcaption
    ) {
      return
    }
    onSaveCaptions(item.id, {
      start_caption: nextStart,
      start_subcaption: nextStartSub,
      end_caption: nextEnd,
      end_subcaption: nextEndSub,
    })
  }

  const missing = item.asset_exists === false
  const showThumb = Boolean(item.asset_id) && brokenId !== item.asset_id && !missing
  const title = item.name || item.filename || 'Untitled clip'

  return (
    <div className="rounded-2xl border border-line bg-surface/60 p-3">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start">
        <div className="relative aspect-video w-full shrink-0 overflow-hidden rounded-xl border border-line bg-black sm:w-40">
          {showThumb ? (
            <img
              src={mediaUrl(`/thumbnails/${item.asset_id}.jpg`)}
              alt={title}
              loading="lazy"
              decoding="async"
              onError={() => setBrokenId(item.asset_id)}
              className="size-full object-cover"
            />
          ) : (
            <div className="grid size-full place-items-center text-text-3">
              <Film className="size-6" />
            </div>
          )}
          {!missing ? (
            <button
              type="button"
              aria-label="Preview clip"
              onClick={() => onPreview(item)}
              className="absolute inset-0 z-10 grid place-items-center bg-black/0 transition hover:bg-black/20"
            >
              <span className="grid size-11 place-items-center rounded-full bg-black/60 text-white ring-1 ring-white/20 backdrop-blur transition hover:bg-black/75">
                <Play className="size-5 fill-current" />
              </span>
            </button>
          ) : null}
          <span className="absolute left-2 top-2 z-20 grid min-w-6 place-items-center rounded-md bg-black/65 px-1.5 py-0.5 text-[10px] font-semibold text-white backdrop-blur">
            {item.item_number || index + 1}
          </span>
        </div>

        <div className="min-w-0 flex-1 space-y-1.5">
          <div className="flex min-w-0 items-start justify-between gap-2">
            <div className="min-w-0">
              <p className="line-clamp-1 text-sm font-medium text-text">{title}</p>
              {item.name && item.filename ? (
                <p className="line-clamp-1 text-[11px] text-text-3">{item.filename}</p>
              ) : null}
            </div>
            <div className="flex shrink-0 items-center gap-1">
              <IconButton
                aria-label="Move to top"
                disabled={moving || index === 0}
                onClick={() => onMove(item.id, 'top')}
                className="size-7"
              >
                <ChevronsUp className="size-4" />
              </IconButton>
              <IconButton
                aria-label="Move up"
                disabled={moving || index === 0}
                onClick={() => onMove(item.id, -1)}
                className="size-7"
              >
                <ChevronUp className="size-4" />
              </IconButton>
              <IconButton
                aria-label="Move down"
                disabled={moving || index === total - 1}
                onClick={() => onMove(item.id, 1)}
                className="size-7"
              >
                <ChevronDown className="size-4" />
              </IconButton>
              <IconButton
                aria-label="Move to bottom"
                disabled={moving || index === total - 1}
                onClick={() => onMove(item.id, 'bottom')}
                className="size-7"
              >
                <ChevronsDown className="size-4" />
              </IconButton>
              <IconButton
                aria-label="Remove clip"
                disabled={moving}
                onClick={() => onRemove(item)}
                className="size-7 text-text-3 hover:text-danger"
              >
                <Trash2 className="size-4" />
              </IconButton>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 text-[11px] text-text-2">
            <span>{item.duration > 0 ? formatDuration(item.duration) : '—'}</span>
            {missing ? (
              <Badge tone="danger">
                <TriangleAlert className="size-3" /> Missing asset
              </Badge>
            ) : null}
          </div>
        </div>
      </div>

      <div className="mt-3 grid gap-2 md:grid-cols-2">
        <label className="block space-y-1">
          <span className="text-[10px] font-semibold uppercase tracking-[0.14em] text-text-3">
            Start text
          </span>
          <Input
            ref={startRef}
            value={start}
            maxLength={CAPTION_MAX_LENGTH}
            placeholder="Caption shown at the start"
            onChange={(event) => setStart(event.target.value.slice(0, CAPTION_MAX_LENGTH))}
            onBlur={commitCaptions}
            onKeyDown={(event) => {
              if (event.key === 'Enter') event.currentTarget.blur()
            }}
            className="h-9"
          />
          <span className="text-[10px] font-medium text-text-3">
            Start second line
          </span>
          <Input
            ref={startSubRef}
            value={startSub}
            maxLength={CAPTION_MAX_LENGTH}
            placeholder="Additional info"
            aria-label="Start second line"
            onChange={(event) =>
              setStartSub(event.target.value.slice(0, CAPTION_MAX_LENGTH))
            }
            onBlur={commitCaptions}
            onKeyDown={(event) => {
              if (event.key === 'Enter') event.currentTarget.blur()
            }}
            className="h-9"
          />
        </label>
        <label className="block space-y-1">
          <span className="text-[10px] font-semibold uppercase tracking-[0.14em] text-text-3">
            End text
          </span>
          <Input
            ref={endRef}
            value={end}
            maxLength={CAPTION_MAX_LENGTH}
            placeholder="Caption shown before the next clip"
            onChange={(event) => setEnd(event.target.value.slice(0, CAPTION_MAX_LENGTH))}
            onBlur={commitCaptions}
            onKeyDown={(event) => {
              if (event.key === 'Enter') event.currentTarget.blur()
            }}
            className="h-9"
          />
          <span className="text-[10px] font-medium text-text-3">
            End second line
          </span>
          <Input
            ref={endSubRef}
            value={endSub}
            maxLength={CAPTION_MAX_LENGTH}
            placeholder="Additional info"
            aria-label="End second line"
            onChange={(event) =>
              setEndSub(event.target.value.slice(0, CAPTION_MAX_LENGTH))
            }
            onBlur={commitCaptions}
            onKeyDown={(event) => {
              if (event.key === 'Enter') event.currentTarget.blur()
            }}
            className="h-9"
          />
        </label>
      </div>
    </div>
  )
}
