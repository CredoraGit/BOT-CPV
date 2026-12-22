import { useState } from 'react';
import type { ReactNode } from 'react';
import { Link } from 'react-router';

import { RowChart, RowSegments } from './DashboardCharts';
import { count, momentLabel, percent, sum } from './dashboardData';
import type { DashboardData, DashboardRow, FigureName } from './dashboardData';

interface Tab {
  label: string;
  /** The figure shown for each row, and what it is called there. */
  figure: FigureName;
  metric: string;
  name: string;
  /** The outcome that stands out in the bar. */
  focus: FigureName | null;
  /** Opens the case list with this filter. */
  status: string;
}
const TABS: Tab[] = [
  { label: 'All', figure: 'verified', metric: 'verified', name: 'Verified', focus: null, status: '' },
  { label: 'Needs review', figure: 'review', metric: 'to review', name: 'To review', focus: 'review', status: 'review' },
  { label: 'DNC', figure: 'dnc', metric: 'DNC hits', name: 'DNC hits', focus: null, status: '' },
  { label: 'Tech errors', figure: 'tech', metric: 'tech errors', name: 'Tech errors', focus: 'tech', status: 'tech' },
];

/** Cases by process, or by CPV Master when one process is chosen. */
export function CasesSection({ data, title }: { data: DashboardData; title: string }) {
  const [tab, setTab] = useState(TABS[0]!);
  const [view, setView] = useState('chart');
  const isAll = tab === TABS[0];
  const rows = data.rows.map((row) => ({
    row,
    received: sum(row.figures.received),
    number: sum(row.figures[tab.figure]),
  }));
  if (!isAll) rows.sort((a, b) => b.number - a.number);
  const most = Math.max(1, ...rows.map((item) => item.received));
  const unit = data.by_hour
    ? `PER HOUR · ${momentLabel(data.moments[0]!)} → ${momentLabel(data.moments.at(-1)!)}`
    : 'PER DAY';
  return (
    <section aria-labelledby="by-process" className="dashboard-cell flex-1 gap-2.5!">
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
        <h2 id="by-process" className="panel-title">
          {title}
        </h2>
        <div className="flex items-center gap-2.5">
          <span className="text-xs text-ink-muted max-[480px]:hidden">
            Click a {view === 'list' ? 'row' : 'chart'} to open its cases
          </span>
          <select aria-label="View" className="view-select" value={view} onChange={(event) => setView(event.target.value)}>
            <option value="list">List view</option>
            <option value="chart">Chart view</option>
          </select>
        </div>
      </div>
      <div role="group" aria-label="Show" className="case-tabs">
        {TABS.map((choice) => (
          <button key={choice.label} type="button" aria-pressed={choice === tab} onClick={() => setTab(choice)}>
            {choice.label}
          </button>
        ))}
      </div>
      {rows.length === 0 && <p className="py-6 text-center text-ink-muted">No CPV Masters yet.</p>}
      <div className={view === 'list' ? 'case-list' : 'case-charts'}>
        {rows.map(({ row, received, number }) => {
          const metric = (
            <span className="row-metric">
              <span className={`dot fill-${tab.figure}`} aria-hidden="true" />
              <span>
                <span className="font-display text-lg leading-6 font-medium">
                  {isAll ? percent(number, received) : count(number)}
                </span>{' '}
                <span className="text-[11px] text-ink-muted">{tab.metric}</span>
              </span>
            </span>
          );
          const hits = sum(row.figures.dnc);
          const dnc = row.dnc_enabled || hits ? `DNC hits ${count(hits)} → Email CPV` : 'DNC check off';
          const name = <span className="font-display text-[15px] font-medium tracking-[.5px] break-words">{row.name}</span>;
          const inner =
            view === 'list' ? (
              <>
                <span className="min-w-0">
                  <span className="block">{name}</span>
                  <span className="text-[11px] text-ink-muted">{count(received)} received</span>
                </span>
                <span className="row-bar">
                  <span className="segments h-2" style={{ width: `${(received / most) * 100}%` }}>
                    <RowSegments row={row} focus={tab.focus} />
                  </span>
                  <span className="text-[11px] text-ink-muted">{dnc}</span>
                </span>
                {metric}
              </>
            ) : (
              <>
                <span className="flex items-baseline justify-between gap-3">
                  {name}
                  {metric}
                </span>
                <span className="mono-label flex justify-between">
                  <span>{unit}</span>
                  <span>{count(received)} received</span>
                </span>
                <RowChart row={row} figure={tab.figure} />
                <span className="segments h-1.5">
                  <RowSegments row={row} focus={null} />
                </span>
                <span className="flex flex-wrap justify-between gap-x-3 text-[11px] text-ink-muted">
                  <span className="inline-flex items-center gap-1.5">
                    <span className="h-0.5 w-3 fill-received" />
                    Received
                    <span className={`ml-1.5 h-0.5 w-3 fill-${tab.figure}`} />
                    {tab.name}
                  </span>
                  <span>{dnc}</span>
                </span>
              </>
            );
          return (
            <RowLink key={row.name} row={row} status={tab.status} className={view === 'list' ? 'case-row' : 'case-chart'}>
              {inner}
            </RowLink>
          );
        })}
      </div>
    </section>
  );
}

interface RowLinkProps {
  row: DashboardRow;
  status: string;
  className: string;
  children: ReactNode;
}

function RowLink({ row, status, className, children }: RowLinkProps) {
  // A new process may not have a CPV Master yet.
  if (row.master_id === null) return <div className={className}>{children}</div>;
  return (
    <Link to={`/cpv-masters/${row.master_id}/cases${status && `?status=${status}`}`} className={className}>
      {children}
    </Link>
  );
}
