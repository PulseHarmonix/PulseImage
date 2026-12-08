import { useEffect, useMemo, useState } from 'react'
import { Film, Image as ImageIcon, Search } from 'lucide-react'
import { Button, Dialog, DialogContent, EmptyState, Input, Spinner } from '../ui'
import { MediaGrid } from '../media/MediaGrid'
import { useHistory } from '../../lib/queries'
import { assetType, parseMetadata } from '../../lib/utils'
import type { Asset } from '../../types'

export function TvAssetPickerDialog({
  open,
  mode,
  taggedOnly = false,
  onOpenChange,
  onSelect,
}: {
  open: boolean
  mode: 'video' | 'image'
  taggedOnly?: boolean
  onOpenChange: (open: boolean) => void
  onSelect: (assets: Asset[]) => void
}) {
  const { data, isLoading, isError, refetch } = useHistory()
  const [search, setSearch] = useState('')
  const [selected, setSelected] = useState<Set<string>>(() => new Set())

  useEffect(() => {
    if (!open) return
    void refetch()
  }, [open, refetch])

  const assets = useMemo(() => {
    const term = search.trim().toLowerCase()
    return (data ?? []).filter((asset) => {
      if (assetType(asset) !== mode) return false
      if (taggedOnly && !asset.ident && !asset.transmission) return false
      if (!term) return true
      const meta = parseMetadata(asset) as { name?: unknown }
      const haystack = [asset.filename, asset.prompt, meta.name]
        .filter((value) => value != null && value !== '')
        .join(' ')
        .toLowerCase()
      return haystack.includes(term)
    })
  }, [data, mode, search, taggedOnly])

  const toggle = (asset: Asset) => {
    setSelected((prev) => {
      const next = new Set(prev)
      if (mode === 'image') {
        return next.has(asset.id) ? new Set() : new Set([asset.id])
      }
      if (next.has(asset.id)) next.delete(asset.id)
      else next.add(asset.id)
      return next
    })
  }

  const confirm = () => {
    const chosen = Array.from(selected)
      .map((id) => (data ?? []).find((asset) => asset.id === id))
      .filter((asset): asset is Asset => Boolean(asset))
    if (!chosen.length) return
    onSelect(mode === 'image' ? chosen.slice(0, 1) : chosen)
    onOpenChange(false)
  }

  const title = mode === 'video' ? 'Add videos' : 'Choose logo'
  const description =
    mode === 'video'
      ? taggedOnly
        ? 'Select one or more videos tagged Ident or Transmission.'
        : 'Select one or more videos from your library to append to the show.'
      : taggedOnly
        ? 'Select a logo image tagged Ident or Transmission.'
        : 'Select a transparent image to use as the show logo.'

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title={title} description={description} className="max-w-5xl">
        <div className="space-y-4">
          <div className="relative">
            <Search className="pointer-events-none absolute left-3 top-1/2 size-3.5 -translate-y-1/2 text-text-3" />
            <Input
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="Search by name, prompt, or filename"
              className="pl-9"
              autoFocus
            />
          </div>

          {isLoading ? (
            <div className="grid min-h-[240px] place-items-center">
              <Spinner className="size-5" />
            </div>
          ) : isError ? (
            <EmptyState
              icon={<Film className="size-6" />}
              title="Could not load your library"
              description="Check that the server is running and try again."
            />
          ) : assets.length === 0 ? (
            <EmptyState
              icon={mode === 'video' ? <Film className="size-6" /> : <ImageIcon className="size-6" />}
              title={mode === 'video' ? 'No videos found' : 'No images found'}
              description={
                search.trim()
                  ? 'Try a different search term.'
                  : taggedOnly
                    ? 'Only assets tagged Ident or Transmission are shown. Tag assets in the Library preview to include them here.'
                    : mode === 'video'
                      ? 'Generate or upload a video to use it in a show.'
                      : 'Generate or upload an image to use it as a logo.'
              }
            />
          ) : (
            <MediaGrid
              assets={assets}
              compact
              selectMode
              selectedIds={selected}
              onToggleSelect={toggle}
            />
          )}

          <div className="flex items-center justify-between gap-3 border-t border-line pt-4">
            <p className="text-[11px] text-text-2">
              {selected.size > 0
                ? `${selected.size} selected`
                : mode === 'video'
                  ? 'Select videos to add'
                  : 'Select an image'}
            </p>
            <div className="flex items-center gap-2">
              <Button size="sm" variant="ghost" onClick={() => onOpenChange(false)}>
                Cancel
              </Button>
              <Button
                size="sm"
                variant="primary"
                onClick={confirm}
                disabled={selected.size === 0}
              >
                {mode === 'video' ? 'Add selected' : 'Use image'}
              </Button>
            </div>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  )
}
