import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AppShell } from './components/AppShell';
import { ChatPage } from './pages/ChatPage';
import { DomainsPage } from './pages/DomainsPage';
import { ExplorerPage } from './pages/ExplorerPage';
import { HealthPage } from './pages/HealthPage';
import { MapPage } from './pages/MapPage';
import { OverviewPage } from './pages/OverviewPage';
import { RulesTriagePage } from './pages/RulesTriagePage';
import { SettingsPage } from './pages/SettingsPage';
import { SourcesPage } from './pages/SourcesPage';
import { TimelinePage } from './pages/TimelinePage';

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 5000,
      retry: 1,
    },
  },
});

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <AppShell>
          <Routes>
            <Route path="/" element={<Navigate to="/overview" replace />} />
            <Route path="/overview" element={<OverviewPage />} />
            <Route path="/timeline" element={<TimelinePage />} />
            <Route path="/map" element={<MapPage />} />
            <Route path="/domains" element={<DomainsPage />} />
            <Route path="/health" element={<HealthPage />} />
            <Route path="/explorer" element={<ExplorerPage />} />
            <Route path="/chat" element={<ChatPage />} />
            <Route path="/sources" element={<SourcesPage />} />
            <Route path="/rules" element={<RulesTriagePage />} />
            <Route path="/settings" element={<SettingsPage />} />
            <Route path="*" element={<Navigate to="/overview" replace />} />
          </Routes>
        </AppShell>
      </BrowserRouter>
    </QueryClientProvider>
  );
}
export default App;
