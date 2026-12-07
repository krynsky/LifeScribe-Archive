import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  ArrowUp,
  ChevronRight,
  FileText,
  Folder,
  HardDrive,
  Search,
  Star,
  X,
} from 'lucide-react';
import { api, formatBytes, type FsEntry } from '../api/client';

interface Props {
  open: boolean;
  initialPath?: string;
  foldersOnly?: boolean;
  title?: string;
  onSelect: (path: string) => void;
  onClose: () => void;
}

export function LocalBrowserModal({
  open,
  initialPath = '',
  foldersOnly = false,
  title,
  onSelect,
  onClose,
}: Props) {
  const [currentPath, setCurrentPath] = useState(initialPath);
  const [selectedEntry, setSelectedEntry] = useState<FsEntry | null>(null);
  const [filterText, setFilterText] = useState('');

  useEffect(() => {
    if (open) {
      setCurrentPath(initialPath);
      setSelectedEntry(null);
      setFilterText('');
    }
  }, [open, initialPath]);

  const { data, isLoading, isError, error } = useQuery({
    queryKey: ['local-fs', currentPath, foldersOnly],
    queryFn: () => api.listFs(currentPath, foldersOnly),
    enabled: open,
  });

  if (!open) return null;

  const q = filterText.trim().toLowerCase();
  const folders = (data?.folders || []).filter((f) => !q || f.name.toLowerCase().includes(q));
  const files = (data?.files || []).filter((f) => !q || f.name.toLowerCase().includes(q));

  const navigateTo = (nextPath: string) => {
    setCurrentPath(nextPath);
    setSelectedEntry(null);
    setFilterText('');
  };

  const confirmSelection = () => {
    if (selectedEntry) {
      onSelect(selectedEntry.path);
      onClose();
    } else if (data?.current_path) {
      onSelect(data.current_path);
      onClose();
    }
  };

  const buttonLabel = selectedEntry
    ? selectedEntry.is_dir
      ? `Select Folder: ${selectedEntry.name}`
      : `Select File: ${selectedEntry.name}`
    : 'Select Current Folder';

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-stone-900/40 p-4 backdrop-blur-[1px]"
      onClick={onClose}
    >
      <div
        className="flex h-[560px] max-h-[88vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-stone-200 bg-white shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between border-b border-stone-200 px-5 py-3.5">
          <div>
            <h2 className="text-sm font-semibold text-stone-900">
              {title || (foldersOnly ? 'Choose Local Folder' : 'Browse Local Folder or File')}
            </h2>
            <p className="text-[11px] text-stone-500">
              {foldersOnly
                ? 'Double-click folders to navigate, then click Select Current Folder.'
                : 'Double-click folders to open them. Select a folder or any file to reference in place (zero copying).'}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-stone-400 hover:bg-stone-100 hover:text-stone-800"
            aria-label="Close file browser"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Breadcrumb + Filter Bar */}
        <div className="flex flex-wrap items-center gap-2 border-b border-stone-200 bg-stone-50/70 px-4 py-2 text-xs">
          <button
            type="button"
            disabled={!data?.parent_path}
            onClick={() => data?.parent_path && navigateTo(data.parent_path)}
            className="inline-flex items-center gap-1 rounded-lg border border-stone-200 bg-white px-2 py-1 text-stone-700 hover:bg-stone-100 disabled:opacity-40"
            title="Up one level"
          >
            <ArrowUp className="h-3.5 w-3.5" />
          </button>

          <div className="flex min-w-0 flex-1 items-center gap-0.5 overflow-x-auto whitespace-nowrap rounded-lg border border-stone-200 bg-white px-2.5 py-1 font-mono text-[11px]">
            {(data?.breadcrumbs || []).map((bc, idx) => (
              <span key={bc.path} className="inline-flex items-center">
                {idx > 0 && <ChevronRight className="mx-0.5 h-3 w-3 text-stone-400" />}
                <button
                  type="button"
                  onClick={() => navigateTo(bc.path)}
                  className="rounded px-1 py-0.5 text-stone-700 hover:bg-teal-50 hover:text-teal-800"
                >
                  {bc.name}
                </button>
              </span>
            ))}
          </div>

          <div className="relative w-44">
            <Search className="pointer-events-none absolute left-2 top-1.5 h-3.5 w-3.5 text-stone-400" />
            <input
              type="text"
              value={filterText}
              onChange={(e) => setFilterText(e.target.value)}
              placeholder="Filter here..."
              className="w-full rounded-lg border border-stone-200 bg-white py-1 pl-7 pr-2 text-xs focus:border-teal-600 focus:outline-none"
            />
          </div>
        </div>

        {/* Body: Left Drives/Shortcuts + Right Directory Contents */}
        <div className="flex min-h-0 flex-1">
          <aside className="hidden w-44 shrink-0 space-y-4 overflow-y-auto border-r border-stone-200 bg-stone-50/40 p-3 text-xs sm:block">
            {(data?.shortcuts.length || 0) > 0 && (
              <div>
                <div className="mb-1 flex items-center gap-1 px-1.5 text-[10px] font-semibold uppercase tracking-wider text-stone-400">
                  <Star className="h-3 w-3" /> Quick Access
                </div>
                <div className="space-y-0.5">
                  {data!.shortcuts.map((sc) => (
                    <button
                      key={sc.path}
                      type="button"
                      onClick={() => navigateTo(sc.path)}
                      className={`block w-full truncate rounded-lg px-2 py-1.5 text-left transition-colors ${
                        data?.current_path === sc.path
                          ? 'bg-teal-50 font-medium text-teal-900'
                          : 'text-stone-700 hover:bg-stone-100'
                      }`}
                      title={sc.path}
                    >
                      {sc.name}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {(data?.drives.length || 0) > 0 && (
              <div>
                <div className="mb-1 flex items-center gap-1 px-1.5 text-[10px] font-semibold uppercase tracking-wider text-stone-400">
                  <HardDrive className="h-3 w-3" /> Drives
                </div>
                <div className="space-y-0.5">
                  {data!.drives.map((dr) => (
                    <button
                      key={dr.path}
                      type="button"
                      onClick={() => navigateTo(dr.path)}
                      className={`block w-full truncate rounded-lg px-2 py-1.5 text-left font-mono transition-colors ${
                        data?.current_path === dr.path
                          ? 'bg-teal-50 font-medium text-teal-900'
                          : 'text-stone-700 hover:bg-stone-100'
                      }`}
                    >
                      {dr.name}
                    </button>
                  ))}
                </div>
              </div>
            )}
          </aside>

          <div className="flex-1 overflow-y-auto p-2 text-xs">
            {isLoading && <div className="py-16 text-center text-stone-400">Reading folder...</div>}
            {isError && (
              <div className="m-3 rounded-xl border border-rose-200 bg-rose-50 p-3 text-rose-800">
                {(error as Error).message}
              </div>
            )}
            {data?.warning && (
              <div className="m-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-amber-800">
                {data.warning}
              </div>
            )}

            {!isLoading && !isError && folders.length === 0 && files.length === 0 && (
              <div className="py-16 text-center text-stone-400">
                {q ? 'No matching items in this folder.' : 'This folder is empty.'}
              </div>
            )}

            <div className="space-y-0.5">
              {folders.map((folder) => {
                const isSel = selectedEntry?.path === folder.path;
                return (
                  <button
                    key={folder.path}
                    type="button"
                    onClick={() => setSelectedEntry(isSel ? null : folder)}
                    onDoubleClick={() => navigateTo(folder.path)}
                    className={`flex w-full items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-left transition-colors ${
                      isSel ? 'bg-teal-100/80 text-teal-950 ring-1 ring-teal-300' : 'text-stone-800 hover:bg-stone-100/80'
                    }`}
                  >
                    <Folder className="h-4 w-4 shrink-0 text-amber-600" />
                    <span className="min-w-0 flex-1 truncate font-medium">{folder.name}</span>
                    <span
                      onClick={(e) => {
                        e.stopPropagation();
                        navigateTo(folder.path);
                      }}
                      className="rounded px-1.5 py-0.5 text-[10px] text-stone-500 hover:bg-white hover:text-teal-800"
                    >
                      Open →
                    </span>
                  </button>
                );
              })}

              {!foldersOnly &&
                files.map((file) => {
                  const isSel = selectedEntry?.path === file.path;
                  return (
                    <button
                      key={file.path}
                      type="button"
                      onClick={() => setSelectedEntry(isSel ? null : file)}
                      onDoubleClick={() => {
                        onSelect(file.path);
                        onClose();
                      }}
                      className={`flex w-full items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-left transition-colors ${
                        isSel ? 'bg-teal-100/80 text-teal-950 ring-1 ring-teal-300' : 'text-stone-700 hover:bg-stone-100/80'
                      }`}
                    >
                      <FileText className="h-4 w-4 shrink-0 text-stone-400" />
                      <span className="min-w-0 flex-1 truncate">{file.name}</span>
                      {file.size !== undefined && (
                        <span className="shrink-0 font-mono text-[11px] text-stone-400">
                          {formatBytes(file.size)}
                        </span>
                      )}
                    </button>
                  );
                })}
            </div>
          </div>
        </div>

        {/* Footer */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-stone-200 bg-stone-50 px-4 py-3 text-xs">
          <div className="min-w-0 flex-1 truncate font-mono text-[11px] text-stone-600">
            {selectedEntry ? selectedEntry.path : data?.current_path || ''}
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-stone-300 bg-white px-3 py-1.5 font-medium text-stone-700 hover:bg-stone-50"
            >
              Cancel
            </button>
            <button
              type="button"
              onClick={confirmSelection}
              disabled={!selectedEntry && !data?.current_path}
              className="rounded-lg bg-teal-700 px-3.5 py-1.5 font-medium text-white hover:bg-teal-800 disabled:opacity-40"
            >
              {buttonLabel}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
