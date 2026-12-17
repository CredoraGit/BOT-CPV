import { useState } from 'react';
import type { ReactNode } from 'react';
import { Link, useSearchParams } from 'react-router';

import { download, errorMessage } from '../api';
import { useAuth } from '../auth';
import { DownloadIcon } from '../components/icons';
import { Button, ErrorNote, Field } from '../components/ui';
import { useLoad } from '../useLoad';
import { shortTime } from './CaseTable';
import { CasesSection } from './DashboardCases';
import { OutcomeBar, RateBars, Sparkline, TrendChart } from './DashboardCharts';
import { count, percent, spanLabel, total } from './dashboardData';
import type { DashboardData, HealthState } from './dashboardData';
import './dashboard.css';

const RANGES = [
  ['today', 'Today'],
  ['7d', '7 days'],
  ['30d', '30 days'],
  ['custom', 'Custom'],
] as const;

/** The address holds the choice, so "back" and bookmarks work. */
function useChoice() {
  const [params, setParams] = useSearchParams();
  const range = RANGES.find(([key]) => key === params.get('range'))?.[0] ?? 'today';
  const query = new URLSearchParams({ range });
  if (Number(params.get('process'))) query.set('process_id', params.get('process')!);
  if (range === 'custom') {
    for (const name of ['start', 'end']) if (params.get(name)) query.set(name, params.get(name)!);
  }
  const choose = (changes: Record<string, string>) => {
    const next = { process: params.get('process') ?? '', range, ...changes };
    setParams(Object.fromEntries(Object.entries(next).filter(([, value]) => value)), { replace: true });
  };
  return { range, process: params.get('process') ?? '', query: query.toString(), choose };
}

export function Dashboard() {
  const { user } = useAuth();
  const choice = useChoice();
  const { data, error } = useLoad<DashboardData>(`/dashboard?${choice.query}`, { every: 60_000 });
  const [problem, setProblem] = useState('');
  const [busy, setBusy] = useState(false);

  async function save() {
    setBusy(true);
    setProblem('');
    try {
      await download(`/dashboard/export?${choice.query}`);
    } catch (failure) {
      setProblem(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="page dashboard gap-4!">
      <title>Dashboard — Credora CPV</title>
      <header className="relative z-3 flex flex-wrap items-center justify-between gap-3.5">
        <div className="flex flex-wrap items-center gap-3.5">
          <h1 className="page-title">Dashboard</h1>
          <span className="live-badge">
            <span aria-hidden="true" />
            LIVE
          </span>
          {data && <span className="text-xs text-ink-muted">Updated {shortTime(data.updated_at)}</span>}
        </div>
        <div className="flex flex-wrap items-center gap-2.5">
          <select
            aria-label="Process"
            className="process-select"
            value={choice.process}
            onChange={(event) => choice.choose({ process: event.target.value })}
          >
            <option value="">All processes</option>
            {data?.processes.map((process) => (
              <option key={process.id} value={process.id}>
                {process.name}
              </option>
            ))}
          </select>
          <RangePicker choice={choice} data={data} />
          <Button className="button-small" disabled={busy || !data} onClick={() => void save()}>
            <DownloadIcon />
            {busy ? 'Exporting…' : 'Export'}
          </Button>
        </div>
      </header>
      {(problem || error) && <ErrorNote>{problem || error}</ErrorNote>}
      {data?.processes.length === 0 && (
        <p className="card p-8 text-center text-ink-muted">
          There is nothing here yet. {user.is_admin ? 'Create a process first.' : 'Ask your IT admin which processes you should see.'}
        </p>
      )}
      {data && data.processes.length > 0 && !error && <Figures data={data} />}
    </div>
  );
}

function RangePicker({ choice, data }: { choice: ReturnType<typeof useChoice>; data: DashboardData | null }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="relative" onKeyDown={(event) => event.key === 'Escape' && setOpen(false)}>
      <div role="group" aria-label="Date range" className="range-buttons">
        {RANGES.map(([key, label]) => (
          <button
            key={key}
            type="button"
            aria-pressed={choice.range === key}
            aria-expanded={key === 'custom' ? open : undefined}
            onClick={() => {
              if (key === 'custom') return setOpen(!open);
              setOpen(false);
              choice.choose({ range: key });
            }}
          >
            {label}
          </button>
        ))}
      </div>
      {open && (
        <form
          aria-label="Custom date range"
          className="range-popup"
          onSubmit={(event) => {
            event.preventDefault();
            const dates = new FormData(event.currentTarget);
            choice.choose({ range: 'custom', start: String(dates.get('start')), end: String(dates.get('end')) });
            setOpen(false);
          }}
        >
          <div className="grid grid-cols-2 gap-2.5">
            <Field label="From" name="start" type="date" required autoFocus defaultValue={data?.start} />
            <Field label="To" name="end" type="date" required defaultValue={data?.end} />
          </div>
          <Button type="submit" className="button-small">
            Apply range
          </Button>
        </form>
      )}
    </div>
  );
}

function Figures({ data }: { data: DashboardData }) {
  const chosen = data.processes.find((process) => process.id === data.process_id);
  const scope = chosen?.name ?? 'All processes';
  const period = spanLabel(data);
  return (
    <div className="dashboard-columns">
      <div className="dashboard-panel rise">
        <Verification data={data} caption={`${scope} · ${period}`} />
        <section aria-labelledby="outcomes" className="dashboard-cell">
          <h2 id="outcomes" className="panel-title">
            Outcomes &amp; exceptions
          </h2>
          <div className="trio">
            <Figure label="Manual review" value={count(total(data, 'review'))} />
            <Figure label="Email CPV" value={count(total(data, 'email'))} />
            <Figure label="Tech errors" value={count(total(data, 'tech'))} />
          </div>
          <OutcomeBar data={data} />
        </section>
        <CasesSection data={data} title={chosen ? `${scope} · cases by CPV Master` : 'Cases by process'} />
      </div>
      <aside className="dashboard-aside rise">
        <NeedsAttention data={data} />
        <TrendChart key={`${data.by_hour} ${data.moments.length}`} data={data} />
        <Health data={data} scope={scope} period={period} />
      </aside>
    </div>
  );
}

function Figure({ label, value, children }: { label: string; value: string; children?: ReactNode }) {
  return (
    <div>
      <span className="panel-label">{label}</span>
      <span className="panel-number">{value}</span>
      {children}
    </div>
  );
}

/** "↗ 6%" compared with the period before. */
function Change({ value, title }: { value: number | null; title: string }) {
  if (value === null || value === 0) return null;
  return (
    <span className={`change ${value > 0 ? 'is-up' : ''}`} title={title}>
      <span aria-hidden="true">{value > 0 ? '↗' : '↘'}</span>
      <span className="sr-only">{value > 0 ? 'up' : 'down'}</span> {Math.abs(value)}%
    </span>
  );
}

function Verification({ data, caption }: { data: DashboardData; caption: string }) {
  const received = total(data, 'received');
  const verified = total(data, 'verified');
  const hits = total(data, 'dnc');
  const { previous_received: before, previous_verified: verifiedBefore } = data;
  const growth = before ? Math.round(((received - before) / before) * 100) : null;
  const better =
    before && received ? Math.round((verified / received) * 100) - Math.round((verifiedBefore / before) * 100) : null;
  const share = received ? (hits / received) * 100 : 0;
  // The limit is always in the middle of the bar.
  const filled = Math.min(100, (share / data.dnc_limit_percent) * 50);
  const off = hits === 0 && !data.rows.some((row) => row.dnc_enabled);
  return (
    <section aria-labelledby="verification" className="dashboard-cell">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3">
        <h2 id="verification" className="panel-title">
          Verification
        </h2>
        <span className="text-xs text-ink-muted">{caption}</span>
      </div>
      <div className="trio">
        <div>
          <span className="panel-label">Received</span>
          <span>
            <span className="panel-number">{count(received)}</span>{' '}
            <Change value={growth} title={`Compared with ${count(before)} in the period before`} />
          </span>
          <Sparkline data={data} />
        </div>
        <div>
          <span className="panel-label">Verified rate</span>
          <span>
            <span className="panel-number">{percent(verified, received)}</span>{' '}
            <Change value={better} title={`Percentage points. The period before: ${percent(verifiedBefore, before)}`} />
          </span>
          <RateBars data={data} />
        </div>
        <div>
          <span className="panel-label">DNC hits</span>
          <span>
            <span className="panel-number">{off ? 'Off' : count(hits)}</span>{' '}
            <span className="text-xs text-ink-muted">
              {off ? 'DNC check off' : received ? `${share.toFixed(1)}% of cases` : ''}
            </span>
          </span>
          <div className="dnc-meter" aria-hidden="true">
            <div>
              <div style={{ width: `${filled}%` }} />
            </div>
            <span className="dnc-mark" />
            <span className="dnc-limit">{data.dnc_limit_percent}% limit</span>
          </div>
        </div>
      </div>
    </section>
  );
}

const ATTENTION = {
  review: ['Manual review', 'review'],
  tech: ['Tech errors', 'tech'],
  queued: ['Queued', 'email'],
} as const;

function NeedsAttention({ data }: { data: DashboardData }) {
  const { user } = useAuth();
  return (
    <section aria-labelledby="attention" className="dashboard-box gap-2">
      <div className="flex items-center justify-between">
        <h2 id="attention" className="panel-title">
          Needs attention
        </h2>
        {data.attention.length > 0 && (
          <span className="mono-label">
            {data.attention.length} {data.attention.length === 1 ? 'ITEM' : 'ITEMS'}
          </span>
        )}
      </div>
      {data.attention.length === 0 && <p className="py-2 text-[13px] text-ink-muted">Nothing needs attention.</p>}
      <div className="attention-list">
        {data.attention.map((item) => {
          const [title, colour] = ATTENTION[item.kind];
          const to =
            item.kind === 'queued'
              ? null
              : item.kind === 'tech' && user.is_admin
                ? '/tech-errors'
                : `/cpv-masters/${item.master_id}/cases?status=${item.kind}`;
          const content = (
            <>
              <span className={`dot fill-${colour}`} aria-hidden="true" />
              <span className="font-display text-2xl leading-7 font-medium">{count(item.count)}</span>
              <span className="min-w-0">
                <span className="block text-[13px] font-medium">{title}</span>
                <span className="block text-[11px] leading-4 text-ink-muted">{item.text}</span>
              </span>
              <span aria-hidden="true" className="text-base text-line-strong">
                {to && '›'}
              </span>
            </>
          );
          return to ? (
            <Link key={item.kind} to={to} className="attention-row">
              {content}
            </Link>
          ) : (
            <div key={item.kind} className="attention-row">
              {content}
            </div>
          );
        })}
      </div>
    </section>
  );
}

const TICK_HEIGHT: Record<HealthState, string> = { idle: '20%', ok: '60%', warn: '100%', down: '100%' };

function duration(seconds: number | null): string {
  if (seconds === null) return '–';
  const whole = Math.round(seconds);
  return whole < 60 ? `${whole}s` : `${Math.floor(whole / 60)}m ${String(whole % 60).padStart(2, '0')}s`;
}

const speed = (ms: number | null) => (ms === null ? '—' : ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`);

function Health({ data, scope, period }: { data: DashboardData; scope: string; period: string }) {
  const { connect_rate: connected, average_seconds: average, per_case: calls } = data.calls;
  const figures = [
    [connected === null ? '–' : `${Math.round(connected * 100)}%`, 'Call connect rate'],
    [duration(average), 'Avg bot call'],
    [calls === null ? '–' : calls.toFixed(1), 'Attempts per case'],
    [count(data.retries_queued), 'Retries queued now'],
  ];
  return (
    <section aria-labelledby="health" className="dashboard-box gap-3.5">
      <div className="flex flex-wrap items-center justify-between gap-x-3">
        <h2 id="health" className="panel-title">
          Bot &amp; system health
        </h2>
        <span className="mono-label">
          {scope} · {period}
        </span>
      </div>
      <dl className="health-figures">
        {figures.map(([value, label]) => (
          <div key={label}>
            <dd className="font-display text-[18px] leading-[22px] font-medium">{value}</dd>
            <dt className="text-[10px] leading-[13px] text-ink-muted">{label}</dt>
          </div>
        ))}
      </dl>
      <div>
        <div className="mono-label pb-1.5">CONNECTIONS · LAST HOUR</div>
        {data.health.map((line) => (
          <div key={line.name} className="health-row">
            <span className={`dot state-${line.state}`} aria-hidden="true" />
            <span className="min-w-0">
              <span className="block text-[13px] font-medium">{line.name}</span>
              <span className="block text-[11px] leading-4 text-ink-muted">{line.text}</span>
            </span>
            <span className="health-ticks" aria-hidden="true">
              {line.ticks.map((state, index) => (
                <span
                  key={index}
                  className={`state-${state}`}
                  style={{ height: TICK_HEIGHT[state] }}
                  title={`${(line.ticks.length - index) * 5} min ago`}
                />
              ))}
            </span>
            <span className="text-right font-mono text-[11px]">{speed(line.average_ms)}</span>
          </div>
        ))}
      </div>
    </section>
  );
}
