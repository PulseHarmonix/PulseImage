import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { AppShell } from './components/shell/AppShell'
import { StudioPage } from './pages/StudioPage'
import { LibraryPage } from './pages/LibraryPage'
import { StoriesPage } from './pages/StoriesPage'
import { MusicVideoPage } from './pages/MusicVideoPage'
import { FramesPage } from './pages/FramesPage'
import { TrimPage } from './pages/TrimPage'
import { VideoAudioPage } from './pages/VideoAudioPage'
import { MusicGeneratorPage } from './pages/MusicGeneratorPage'
import { PlayerPage } from './pages/PlayerPage'
import { MotionPage } from './pages/MotionPage'
import { VoicesPage } from './pages/VoicesPage'
import { ModelsPage } from './pages/ModelsPage'
import { AdminPage, SettingsPage } from './pages/SettingsPage'
import { TvModePage } from './pages/TvModePage'
import { TvStreamPage } from './pages/TvStreamPage'

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      refetchOnWindowFocus: false,
    },
  },
})

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <Routes>
          <Route element={<AppShell />}>
            <Route index element={<StudioPage />} />
            <Route path="library" element={<LibraryPage />} />
            <Route path="stories" element={<StoriesPage />} />
            <Route path="tv" element={<TvModePage />} />
            <Route path="music" element={<MusicVideoPage />} />
            <Route path="motion" element={<MotionPage />} />
            <Route path="songs" element={<MusicGeneratorPage />} />
            <Route path="player" element={<PlayerPage />} />
            <Route path="frames" element={<FramesPage />} />
            <Route path="trim" element={<TrimPage />} />
            <Route path="video-audio" element={<VideoAudioPage />} />
            <Route path="voices" element={<VoicesPage />} />
            <Route path="models" element={<ModelsPage />} />
            <Route path="settings" element={<SettingsPage />} />
            <Route path="admin" element={<AdminPage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Route>
          <Route path="/tv/stream" element={<TvStreamPage />} />
          <Route path="/tv/stream/:showId" element={<TvStreamPage />} />
        </Routes>
      </BrowserRouter>
    </QueryClientProvider>
  )
}
