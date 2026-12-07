import { Lock } from 'lucide-react';

const DOMAIN_COLORS: Record<string, string> = {
  Health: 'bg-rose-50 text-rose-800 border-rose-200',
  Finance: 'bg-emerald-50 text-emerald-800 border-emerald-200',
  Location: 'bg-sky-50 text-sky-800 border-sky-200',
  Media: 'bg-amber-50 text-amber-800 border-amber-200',
  Websites: 'bg-violet-50 text-violet-800 border-violet-200',
  Work: 'bg-indigo-50 text-indigo-800 border-indigo-200',
  Communication: 'bg-cyan-50 text-cyan-800 border-cyan-200',
  Knowledge: 'bg-teal-50 text-teal-800 border-teal-200',
  Bookmarks: 'bg-orange-50 text-orange-800 border-orange-200',
  Genealogy: 'bg-lime-50 text-lime-800 border-lime-200',
  'Social Media': 'bg-fuchsia-50 text-fuchsia-800 border-fuchsia-200',
  Sports: 'bg-blue-50 text-blue-800 border-blue-200',
  Misc: 'bg-stone-100 text-stone-700 border-stone-200',
  Unclassified: 'bg-stone-100 text-stone-600 border-stone-300 border-dashed',
};

export function DomainBadge({ domain, source }: { domain: string; source?: string }) {
  const cls = DOMAIN_COLORS[domain] || 'bg-stone-100 text-stone-700 border-stone-200';
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-xs font-medium ${cls}`}
      title={source ? `Classification provenance: ${source}` : undefined}
    >
      {source === 'manual' && <Lock className="h-3 w-3 opacity-75" />}
      {domain}
    </span>
  );
}

export function AvailabilityBadge({ status }: { status: string }) {
  if (status === 'available') {
    return (
      <span className="inline-flex items-center rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-700">
        Available
      </span>
    );
  }
  if (status === 'missing') {
    return (
      <span className="inline-flex items-center rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-medium text-amber-800">
        Missing
      </span>
    );
  }
  return (
    <span className="inline-flex items-center rounded-full bg-rose-100 px-2 py-0.5 text-[11px] font-medium text-rose-800">
      Offline Drive
    </span>
  );
}

export function ExtractionStatusBadge({ status }: { status: string }) {
  const map: Record<string, string> = {
    ready: 'bg-teal-50 text-teal-800 border-teal-200',
    partial: 'bg-amber-50 text-amber-800 border-amber-200',
    metadata_only: 'bg-sky-50 text-sky-800 border-sky-200',
    unsupported: 'bg-stone-100 text-stone-600 border-stone-200',
    failed: 'bg-rose-50 text-rose-800 border-rose-200',
  };
  const label = status.replace('_', ' ');
  return (
    <span className={`inline-flex items-center rounded-md border px-1.5 py-0.5 text-[11px] font-medium capitalize ${map[status] || map.unsupported}`}>
      {label}
    </span>
  );
}
