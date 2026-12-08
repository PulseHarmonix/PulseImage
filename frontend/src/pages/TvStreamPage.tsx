import { useEffect, useRef, useState } from 'react'
import Hls from 'hls.js'
import { mediaUrl } from '../lib/api'
import { useTvChannel } from '../lib/queries'

const NATIVE_HLS_SUPPORTED =
  typeof document !== 'undefined' &&
  Boolean(document.createElement('video').canPlayType('application/vnd.apple.mpegurl'))
const HLS_JS_SUPPORTED = typeof window !== 'undefined' && Hls.isSupported()

export function TvStreamPage() {
  const channelQuery = useTvChannel(1000)
  const channel = channelQuery.data?.channel
  const hlsUrl = channel?.hls_url?.trim() ?? ''
  const offAir = channel?.mode === 'off_air'
  const offline = channelQuery.isError

  const [blockedUrl, setBlockedUrl] = useState<string | null>(null)
  const [retryCount, setRetryCount] = useState(0)
  const [retrying, setRetrying] = useState(false)
  const videoRef = useRef<HTMLVideoElement | null>(null)
  const clickToStart = Boolean(hlsUrl) && blockedUrl === hlsUrl

  useEffect(() => {
    document.title = channel?.show?.title?.trim() || 'Pulse TV'
  }, [channel?.show?.title])

  useEffect(() => {
    const previousBodyOverflow = document.body.style.overflow
    const previousRootOverflow = document.documentElement.style.overflow
    document.body.style.overflow = 'hidden'
    document.documentElement.style.overflow = 'hidden'
    return () => {
      document.body.style.overflow = previousBodyOverflow
      document.documentElement.style.overflow = previousRootOverflow
    }
  }, [])

  useEffect(() => {
    const video = videoRef.current
    if (!video) return

    if (!hlsUrl) {
      video.removeAttribute('src')
      video.load()
      return
    }

    const src = mediaUrl(hlsUrl)
    let hls: Hls | null = null
    let disposed = false
    let retryTimer: number | null = null

    const clearRetryTimer = () => {
      if (retryTimer !== null) {
        window.clearTimeout(retryTimer)
        retryTimer = null
      }
    }

    const requestRetry = () => {
      if (disposed || retryTimer !== null) return
      setRetrying(true)
      retryTimer = window.setTimeout(() => {
        retryTimer = null
        setRetryCount((value) => value + 1)
      }, 1200)
    }

    const play = () => {
      void video
        .play()
        .then(() => setBlockedUrl(null))
        .catch(() => setBlockedUrl(hlsUrl))
    }

    if (NATIVE_HLS_SUPPORTED) {
      video.src = src
      video.addEventListener('loadedmetadata', play)
    } else if (HLS_JS_SUPPORTED) {
      hls = new Hls()
      hls.loadSource(src)
      hls.attachMedia(video)
      hls.on(Hls.Events.MANIFEST_PARSED, play)
      hls.on(Hls.Events.FRAG_BUFFERED, () => setRetrying(false))
      hls.on(Hls.Events.ERROR, (_event, data) => {
        if (disposed || !data.fatal || !hls) return
        if (data.type === Hls.ErrorTypes.NETWORK_ERROR) {
          hls.startLoad()
        } else if (data.type === Hls.ErrorTypes.MEDIA_ERROR) {
          hls.recoverMediaError()
        }
        requestRetry()
      })
    }

    let lastProgressAt = Date.now()
    let lastCurrentTime = video.currentTime
    const watchdog = window.setInterval(() => {
      if (disposed) return
      if (video.paused || video.ended) {
        lastProgressAt = Date.now()
        lastCurrentTime = video.currentTime
        return
      }
      if (Math.abs(video.currentTime - lastCurrentTime) > 0.01) {
        lastCurrentTime = video.currentTime
        lastProgressAt = Date.now()
      } else if (Date.now() - lastProgressAt > 6000) {
        lastProgressAt = Date.now()
        setRetrying(true)
        setRetryCount((value) => value + 1)
      }
    }, 1000)

    return () => {
      disposed = true
      clearRetryTimer()
      window.clearInterval(watchdog)
      video.removeEventListener('loadedmetadata', play)
      if (hls) hls.destroy()
      video.removeAttribute('src')
      video.load()
    }
  }, [hlsUrl, retryCount])

  const handleStartClick = () => {
    const video = videoRef.current
    if (!video) return
    void video
      .play()
      .then(() => setBlockedUrl(null))
      .catch(() => setBlockedUrl(hlsUrl))
  }

  const handlePlaying = () => {
    setBlockedUrl(null)
    setRetrying(false)
  }

  const showSlate = offline || offAir || !hlsUrl
  const showTuning = retrying && Boolean(hlsUrl) && !showSlate
  const slateLabel = offline ? 'Offline' : offAir ? 'Off Air' : 'Tuning in'

  return (
    <div className="fixed inset-0 overflow-hidden bg-black">
      <video
        ref={videoRef}
        className="absolute inset-0 h-full w-full bg-black object-contain"
        playsInline
        preload="auto"
        onPlaying={handlePlaying}
      />

      {showTuning ? (
        <div className="pointer-events-none absolute left-1/2 top-4 z-30 -translate-x-1/2 rounded-full border border-white/15 bg-black/60 px-3 py-1">
          <span className="text-[10px] font-medium uppercase tracking-[0.35em] text-white/60">
            Tuning
          </span>
        </div>
      ) : null}

      {showSlate ? (
        <div className="absolute inset-0 z-10 flex flex-col items-center justify-center gap-3 bg-black text-center">
          <p className="font-display text-[11px] font-medium uppercase tracking-[0.55em] text-white/35">
            Pulse TV
          </p>
          <p className="text-sm text-white/30">{slateLabel}</p>
        </div>
      ) : null}

      {clickToStart && hlsUrl && !showSlate ? (
        <button
          type="button"
          onClick={handleStartClick}
          aria-label="Start playback"
          className="absolute inset-0 z-20 grid place-items-center bg-black/45"
        >
          <span className="flex flex-col items-center gap-4">
            <span className="grid size-16 place-items-center rounded-full border border-white/30 bg-white/10">
              <span className="ml-1 block h-0 w-0 border-y-[10px] border-l-[16px] border-y-transparent border-l-white/90" />
            </span>
            <span className="text-[11px] font-medium uppercase tracking-[0.35em] text-white/70">
              Click to start
            </span>
          </span>
        </button>
      ) : null}
    </div>
  )
}
