import { useState, type ReactNode } from 'react';
import { NavLink } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Archive,
  BarChart3,
  Bot,
  FolderOpen,
  FolderSearch,
  FolderSync,
  Globe2,
  HardDrive,
  HeartPulse,
  KeyRound,
  LayoutDashboard,
  LogOut,
  Menu,
  PieChart,
  Settings,
  ShieldCheck,
  SlidersHorizontal,
  X,
} from 'lucide-react';
import { api } from '../api/client';
import { LocalBrowserModal } from './LocalBrowserModal';

const INSIGHTS_NAV = [
  { to: '/overview', label: 'Overview', icon: LayoutDashboard, desc: 'Archive KPIs & snapshots' },
  { to: '/timeline', label: 'Life Timeline', icon: BarChart3, desc: 'Activity across decades' },
  { to: '/map', label: 'Travel Map', icon: Globe2, desc: 'Offline GPS & places' },
  { to: '/domains', label: 'Domains & Mentions', icon: PieChart, desc: 'Breakdown & sparklines' },
  { to: '/health', label: 'Archive Health', icon: HeartPulse, desc: 'Duplicates, missing & OCR' },
];

const WORKSPACE_NAV = [
  { to: '/explorer', label: 'Explorer', icon: FolderSearch, desc: 'Search, facets & metadata' },
  { to: '/chat', label: 'Archive Chat', icon: Bot, desc: 'Grounded AI & citations' },
  { to: '/sources', label: 'Sources & Scans', icon: FolderSync, desc: 'Folders, files & mapping' },
  { to: '/rules', label: 'Rules & Triage', icon: SlidersHorizontal, desc: 'Bulk triage, rules & AI queue' },
  { to: '/settings', label: 'Settings', icon: Settings, desc: 'Storage, domains, tags & MCP' },
];

export function AppShell({ children }: { children: ReactNode }) {
  const [mobileOpen, setMobileOpen] = useState(false);
  const [setupDir, setSetupDir] = useState('');
  const [setupBrowserOpen, setSetupBrowserOpen] = useState(false);
  const [setupDismissed, setSetupDismissed] = useState(false);
  const [lanTokenInput, setLanTokenInput] = useState('');
  const qc = useQueryClient();

  const { data: auth } = useQuery({
    queryKey: ['auth-status'],
    queryFn: api.getAuthStatus,
    staleTime: 30000,
  });

  const lanLocked = Boolean(auth?.lan_auth_enabled && !auth.authenticated);

  const loginMutation = useMutation({
    mutationFn: (token: string) => api.lanLogin(token),
    onSuccess: () => {
      setLanTokenInput('');
      qc.invalidateQueries();
    },
  });

  const logoutMutation = useMutation({
    mutationFn: api.lanLogout,
    onSuccess: () => {
      qc.invalidateQueries();
    },
  });

  const { data: status } = useQuery({
    queryKey: ['system-status'],
    queryFn: api.getSystemStatus,
    enabled: !lanLocked,
    refetchInterval: 10000,
  });

  const setupMutation = useMutation({
    mutationFn: (dir: string) => api.setupStorage(dir),
    onSuccess: () => {
      qc.invalidateQueries();
      setSetupDismissed(true);
    },
  });

  if (lanLocked) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#f7f6f2] p-6 text-stone-900">
        <div className="w-full max-w-md rounded-2xl border border-stone-200 bg-white p-6 shadow-sm">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-teal-700 text-white">
              <KeyRound className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-base font-semibold text-stone-900">LifeScribe Archive — LAN Sign In</h1>
              <p className="text-xs text-stone-500">Enter your server&apos;s LIFESCRIBE_LAN_TOKEN to unlock this session.</p>
            </div>
          </div>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (lanTokenInput.trim()) loginMutation.mutate(lanTokenInput.trim());
            }}
            className="mt-5 space-y-3"
          >
            <input
              type="password"
              value={lanTokenInput}
              onChange={(e) => setLanTokenInput(e.target.value)}
              placeholder="LAN access token"
              autoFocus
              className="w-full rounded-xl border border-stone-300 bg-stone-50 px-3.5 py-2.5 font-mono text-sm focus:border-teal-600 focus:bg-white focus:outline-none"
            />
            {loginMutation.isError && (
              <div className="text-xs text-rose-700">{(loginMutation.error as Error).message}</div>
            )}
            <button
              type="submit"
              disabled={!lanTokenInput.trim() || loginMutation.isPending}
              className="w-full rounded-xl bg-teal-700 px-4 py-2.5 text-sm font-medium text-white hover:bg-teal-800 disabled:opacity-50"
            >
              {loginMutation.isPending ? 'Verifying…' : 'Unlock Archive'}
            </button>
          </form>
        </div>
      </div>
    );
  }

  const needsSetup = Boolean(status?.storage.needs_setup && !setupDismissed);
  const effectiveSetupDir = setupDir || status?.storage.suggested_default || '';

  return (
    <div className="flex min-h-screen bg-[#f7f6f2] text-stone-900">
      {/* Mobile header */}
      <div className="fixed inset-x-0 top-0 z-30 flex h-14 items-center justify-between border-b border-stone-200 bg-white px-4 lg:hidden">
        <div className="flex items-center gap-2 font-semibold text-stone-900">
          <Archive className="h-5 w-5 text-teal-700" />
          <span>LifeScribe Archive</span>
        </div>
        <button
          type="button"
          onClick={() => setMobileOpen(!mobileOpen)}
          className="rounded-lg p-2 text-stone-600 hover:bg-stone-100"
          aria-label="Toggle navigation"
        >
          {mobileOpen ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
        </button>
      </div>

      {/* Mobile backdrop */}
      {mobileOpen && (
        <div
          className="fixed inset-0 z-30 bg-stone-900/25 lg:hidden"
          onClick={() => setMobileOpen(false)}
        />
      )}

      {/* Sidebar */}
      <aside
        className={`fixed inset-y-0 left-0 z-40 flex w-64 shrink-0 flex-col border-r border-stone-200 bg-white transition-transform lg:static lg:translate-x-0 ${
          mobileOpen ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        <div className="flex items-center gap-2.5 border-b border-stone-200 px-5 py-4">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-teal-700 text-white shadow-xs">
            <Archive className="h-5 w-5" />
          </div>
          <div>
            <div className="text-sm font-semibold tracking-tight text-stone-900">LifeScribe Archive</div>
            <div className="flex items-center gap-1 text-[11px] text-teal-700">
              <ShieldCheck className="h-3 w-3" />
              <span>Local Zero-AI Core</span>
            </div>
          </div>
        </div>

        <nav className="flex-1 space-y-4 overflow-y-auto p-3">
          <div>
            <div className="px-3 pb-1 text-[10px] font-semibold uppercase tracking-wider text-stone-400">
              Insights
            </div>
            <div className="space-y-0.5">
              {INSIGHTS_NAV.map(({ to, label, icon: Icon, desc }) => (
                <NavLink
                  key={to}
                  to={to}
                  onClick={() => setMobileOpen(false)}
                  className={({ isActive }) =>
                    `flex items-start gap-2.5 rounded-xl px-3 py-2 transition-colors ${
                      isActive
                        ? 'bg-teal-50 text-teal-900 ring-1 ring-teal-200/80'
                        : 'text-stone-700 hover:bg-stone-100/80'
                    }`
                  }
                >
                  <Icon className="mt-0.5 h-4 w-4 shrink-0" />
                  <div className="min-w-0">
                    <div className="text-xs font-semibold leading-tight">{label}</div>
                    <div className="truncate text-[11px] text-stone-500">{desc}</div>
                  </div>
                </NavLink>
              ))}
            </div>
          </div>

          <div>
            <div className="px-3 pb-1 text-[10px] font-semibold uppercase tracking-wider text-stone-400">
              Workspace
            </div>
            <div className="space-y-0.5">
              {WORKSPACE_NAV.map(({ to, label, icon: Icon, desc }) => (
                <NavLink
                  key={to}
                  to={to}
                  onClick={() => setMobileOpen(false)}
                  className={({ isActive }) =>
                    `flex items-start gap-2.5 rounded-xl px-3 py-2 transition-colors ${
                      isActive
                        ? 'bg-teal-50 text-teal-900 ring-1 ring-teal-200/80'
                        : 'text-stone-700 hover:bg-stone-100/80'
                    }`
                  }
                >
                  <Icon className="mt-0.5 h-4 w-4 shrink-0" />
                  <div className="min-w-0">
                    <div className="text-xs font-semibold leading-tight">{label}</div>
                    <div className="truncate text-[11px] text-stone-500">{desc}</div>
                  </div>
                </NavLink>
              ))}
            </div>
          </div>
        </nav>

        {/* Storage footer */}
        <div className="border-t border-stone-200 bg-stone-50/70 p-3.5 text-xs">
          <div className="flex items-center justify-between text-stone-500">
            <span className="flex items-center gap-1.5 font-medium text-stone-700">
              <HardDrive className="h-3.5 w-3.5 text-teal-700" />
              Archive Storage
            </span>
            <span className="rounded bg-stone-200/70 px-1.5 py-0.5 text-[10px] font-medium text-stone-700">
              {(status?.totals.items ?? 0).toLocaleString()} items
            </span>
          </div>
          <div
            className="mt-1.5 truncate font-mono text-[11px] text-stone-600"
            title={status?.storage.data_dir || ''}
          >
            {status?.storage.data_dir || 'Loading...'}
          </div>
          <div className="mt-1 flex items-center justify-between text-[10px] text-stone-400">
            <span>
              Source: {status?.storage.resolution_source || '—'} · Phase {status?.phase ?? 4}
            </span>
            {auth?.lan_auth_enabled && (
              <button
                type="button"
                onClick={() => logoutMutation.mutate()}
                className="inline-flex items-center gap-0.5 text-stone-500 hover:text-rose-700"
                title="Sign out of LAN session"
              >
                <LogOut className="h-3 w-3" /> Sign out
              </button>
            )}
          </div>
        </div>
      </aside>

      {/* Main Content */}
      <main className="min-w-0 flex-1 pt-14 lg:pt-0">
        {needsSetup && (
          <div className="border-b border-teal-200 bg-teal-50/90 px-6 py-4">
            <div className="mx-auto flex max-w-6xl flex-col gap-3 md:flex-row md:items-center md:justify-between">
              <div>
                <div className="text-sm font-semibold text-teal-950">
                  Confirm your LifeScribe Archive Data Directory
                </div>
                <p className="text-xs text-teal-800">
                  Generated SQLite database, thumbnails, uploads, and logs live in one folder. Original source files stay untouched in place.
                </p>
              </div>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  if (effectiveSetupDir.trim()) setupMutation.mutate(effectiveSetupDir.trim());
                }}
                className="flex flex-1 flex-wrap items-center gap-2 md:max-w-xl"
              >
                <input
                  type="text"
                  value={effectiveSetupDir}
                  onChange={(e) => setSetupDir(e.target.value)}
                  className="min-w-[220px] flex-1 rounded-lg border border-teal-300 bg-white px-3 py-1.5 font-mono text-xs text-stone-800 focus:border-teal-600 focus:outline-none"
                  placeholder="D:\My Data\App Data\LifeScribe Archive"
                />
                <button
                  type="button"
                  onClick={() => setSetupBrowserOpen(true)}
                  className="inline-flex items-center gap-1 rounded-lg border border-teal-300 bg-white px-3 py-1.5 text-xs font-medium text-teal-900 hover:bg-teal-100"
                >
                  <FolderOpen className="h-3.5 w-3.5" />
                  Browse…
                </button>
                <button
                  type="submit"
                  disabled={setupMutation.isPending}
                  className="rounded-lg bg-teal-700 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-teal-800 disabled:opacity-50"
                >
                  {setupMutation.isPending ? 'Saving...' : 'Confirm Location'}
                </button>
              </form>
            </div>
            {setupMutation.isError && (
              <div className="mx-auto mt-2 max-w-6xl text-xs text-rose-700">
                {(setupMutation.error as Error).message}
              </div>
            )}
          </div>
        )}
        <div className="mx-auto max-w-[1440px] p-4 sm:p-6">{children}</div>
      </main>
      <LocalBrowserModal
        open={setupBrowserOpen}
        initialPath={effectiveSetupDir}
        foldersOnly
        title="Choose LifeScribe Archive Data Directory"
        onSelect={(picked) => setSetupDir(picked)}
        onClose={() => setSetupBrowserOpen(false)}
      />
    </div>
  );
}
