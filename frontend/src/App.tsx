import { useEffect } from 'react';
import { Routes, Route } from 'react-router';
import { Layout } from './components/Layout';
import { ChatPage } from './pages/ChatPage';
import { DashboardPage } from './pages/DashboardPage';
import { InsightsPage } from './pages/InsightsPage';
import { RemindersPage } from './pages/RemindersPage';
import { SettingsPage } from './pages/SettingsPage';
import { GetStartedPage } from './pages/GetStartedPage';
import { AgentsPage } from './pages/AgentsPage';
import { DataSourcesPage } from './pages/DataSourcesPage';
import { LogsPage } from './pages/LogsPage';
import { IgDigestPage } from './pages/IgDigestPage';
import { CommandPalette } from './components/CommandPalette';
import { Toaster } from './components/ui/sonner';
import { WordTranslator } from './components/Translate/WordTranslator';
import { useChats } from './hooks/useChats';
import { useAppStore } from './lib/store';
import { fetchModels, fetchServerInfo, fetchSavings } from './lib/api';

export default function App() {
  const setModels = useAppStore((s) => s.setModels);
  const setModelsLoading = useAppStore((s) => s.setModelsLoading);
  const setServerInfo = useAppStore((s) => s.setServerInfo);
  const setSavings = useAppStore((s) => s.setSavings);
  const settings = useAppStore((s) => s.settings);
  const commandPaletteOpen = useAppStore((s) => s.commandPaletteOpen);
  const setCommandPaletteOpen = useAppStore((s) => s.setCommandPaletteOpen);

  useChats(settings.apiUrl, settings.apiKey);

  // Apply theme class to <html>
  useEffect(() => {
    const root = document.documentElement;
    const system = window.matchMedia('(prefers-color-scheme: dark)');
    const apply = () => {
      const dark = settings.theme === 'dark' || (settings.theme === 'system' && system.matches);
      root.classList.toggle('dark', dark);
      root.classList.toggle('light', settings.theme === 'light');
    };
    apply();
    // Dialogs and notices take their colours from the class, not from the system.
    system.addEventListener('change', apply);
    return () => system.removeEventListener('change', apply);
  }, [settings.theme]);

  useEffect(() => {
    const root = document.documentElement;
    root.dataset.fontSize = settings.fontSize;
    return () => { delete root.dataset.fontSize; };
  }, [settings.fontSize]);

  useEffect(() => {
    let cancelled = false;
    setModelsLoading(true);
    setModels([]);
    fetchModels()
      .then((m) => {
        if (!cancelled) setModels(m);
      })
      .catch(() => {})
      .finally(() => {
        if (!cancelled) setModelsLoading(false);
      });
    return () => { cancelled = true; };
  }, [setModels, setModelsLoading, settings.apiUrl]);

  // Fetch server info
  useEffect(() => {
    let cancelled = false;
    setServerInfo(null);
    fetchServerInfo().then((info) => { if (!cancelled) setServerInfo(info); }).catch(() => {});
    return () => { cancelled = true; };
  }, [setServerInfo, settings.apiUrl]);

  useEffect(() => {
    const refresh = () =>
      fetchSavings()
        .then(setSavings)
        .catch(() => {});
    refresh();
    const interval = setInterval(refresh, 30000);
    return () => clearInterval(interval);
  }, [setSavings]);

  const togglePart = useAppStore((s) => s.togglePart);

  // Global keyboard shortcuts
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key === 'k') {
        e.preventDefault();
        setCommandPaletteOpen(!commandPaletteOpen);
      }
      if ((e.metaKey || e.ctrlKey) && e.key === 'i') {
        e.preventDefault();
        togglePart('systemPanelOpen');
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [commandPaletteOpen, setCommandPaletteOpen, togglePart]);

  return (
    <>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<ChatPage />} />
          <Route path="dashboard" element={<DashboardPage />} />
          <Route path="insights" element={<InsightsPage />} />
          <Route path="reminders" element={<RemindersPage />} />
          <Route path="settings" element={<SettingsPage />} />
          <Route path="get-started" element={<GetStartedPage />} />
          <Route path="data-sources" element={<DataSourcesPage />} />
          <Route path="agents" element={<AgentsPage />} />
          <Route path="logs" element={<LogsPage />} />
          <Route path="ig-digest" element={<IgDigestPage />} />
        </Route>
      </Routes>
      <Toaster position="bottom-right" />
      <WordTranslator />
      {commandPaletteOpen && <CommandPalette />}
    </>
  );
}
