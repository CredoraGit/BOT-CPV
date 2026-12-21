import { useState } from 'react';

import { download, errorMessage } from '../api';
import { DownloadIcon } from '../components/icons';
import { RangePicker } from '../components/RangePicker';
import type { RangeName } from '../components/RangePicker';
import { Badge, Button, ErrorNote } from '../components/ui';
import { dayAndTime, periodLabel } from '../period';
import { useLoad } from '../useLoad';
import { SearchBox, useSearchText } from './CaseTable';
import { ReportDrawer } from './ReportDrawer';
import { DNC_TONES, EMAIL_TONES, RESULT_TONES, count } from './reportData';
import type { MasterChoice, ReportData, ReportLine } from './reportData';
import './reports.css';

interface Filters {
  process_id: number | null;
  master_id: number | null;
  range: RangeName;
  start?: string;
  end?: string;
  dnc: string | null;
  call: string | null;
  disposition: string | null;
  email: string | null;
}
const NO_FILTERS: Filters = {
  process_id: null,
  master_id: null,
  range: 'today',
  dnc: null,
  call: null,
  disposition: null,
  email: null,
};
const WORDS = [
  ['dnc', 'DNC status', 'DNC: any', Object.keys(DNC_TONES)],
  [
    'call',
    'Call status',
    'Call status: any',
    [
      'Connected',
      'No answer',
      'Busy',
      'Not successful',
      'Call back',
      'No result',
      'Not called',
      'Queued',
      'Bot calling',
    ],
  ],
  ['disposition', 'Disposition', 'Disposition: any', Object.keys(RESULT_TONES)],
  ['email', 'Email status', 'Email: any', Object.keys(EMAIL_TONES)],
] as const;

const OTHER_REPORTS = [
  ['DNC report', 'Soon'],
  ['Email verification report', 'Soon'],
  ['CDR report', 'Parked'],
];

export function Reports() {
  const [filters, setFilters] = useState(NO_FILTERS);
  const [page, setPage] = useState(0);
  const { typed, setTyped, text } = useSearchText();
  const [openCase, setOpenCase] = useState<ReportLine | null>(null);
  const [showFields, setShowFields] = useState(true);
  // Another search starts at its first page.
  const [searched, setSearched] = useState(text);
  if (searched !== text) {
    setSearched(text);
    setPage(0);
  }
  const { data: masters } = useLoad<MasterChoice[]>('/reports/cpv/choices');
  const { data, error } = useLoad<ReportData>('/reports/cpv', { body: { ...filters, text, page } });

  const choose = (changes: Partial<Filters>) => {
    setFilters({ ...filters, ...changes });
    setPage(0);
  };
  return (
    <div className="page gap-4!">
      <title>CPV report — Credora CPV</title>
      <header className="relative z-3 flex flex-wrap items-center justify-between gap-3">
        <h1 className="page-title">Reports</h1>
        <ExportMenu body={{ ...filters, text }} disabled={!data || data.summary.cases === 0} />
      </header>

      <div className="report-types" aria-label="Report type" role="group">
        <span aria-current="page">CPV report</span>
        {OTHER_REPORTS.map(([name, when]) => (
          <span key={name}>
            {name} <small>{when}</small>
          </span>
        ))}
      </div>

      <section aria-label="Filters" className="report-card relative z-2 flex flex-col gap-3 px-4.5 py-4">
        <div className="flex flex-wrap items-center gap-2">
          <SearchBox
            label="Search report"
            placeholder="Case ID, app ref, name, mobile…"
            value={typed}
            onChange={setTyped}
          />
          <MasterFilter masters={masters ?? []} filters={filters} onChoose={choose} />
          <RangePicker
            label="Inserted date"
            range={filters.range}
            start={data?.start}
            end={data?.end}
            // Dates of an earlier choice must not stay behind.
            onChoose={(choice) => choose({ start: undefined, end: undefined, ...choice })}
          />
          <button
            type="button"
            className="text-link px-2 text-xs"
            onClick={() => {
              setTyped('');
              choose({ start: undefined, end: undefined, ...NO_FILTERS });
            }}
          >
            Reset
          </button>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <span className="field-label mr-0.5 text-[11px]!">Filter by</span>
          {WORDS.map(([name, label, any, words]) => (
            <select
              key={name}
              aria-label={label}
              className="filter-select"
              value={filters[name] ?? ''}
              onChange={(event) => choose({ [name]: event.target.value || null })}
            >
              <option value="">{any}</option>
              {words.map((word) => (
                <option key={word}>{word}</option>
              ))}
            </select>
          ))}
          {data && (
            <span className="ml-auto text-xs text-ink-muted">
              Inserted · {periodLabel(data.start, data.end, data.today)}
            </span>
          )}
        </div>
        {text && <p className="text-xs text-ink-muted">Hidden (masked) values are only found when typed completely.</p>}
      </section>

      {error && <ErrorNote>{error}</ErrorNote>}
      {!data && !error && <p className="report-card p-8 text-center text-ink-muted">Loading…</p>}
      {data && !error && (
        <>
          <Totals summary={data.summary} />
          <section aria-label="CPV report" className="report-card flex flex-col overflow-hidden">
            <div className="flex flex-wrap items-center justify-between gap-2.5 border-b border-[#e6e9ef] px-4.5 py-3.5">
              <div className="text-[13px]">
                <strong role="status">
                  {count(data.summary.cases)} {data.summary.cases === 1 ? 'case' : 'cases'}
                </strong>{' '}
                <span className="text-ink-muted">
                  · click a row for the full case and timeline · scroll sideways for all columns
                </span>
              </div>
              <label className="inline-flex cursor-pointer items-center gap-2 text-xs">
                <input
                  type="checkbox"
                  className="accent-brand"
                  checked={showFields}
                  onChange={(event) => setShowFields(event.target.checked)}
                />
                Show case detail columns
              </label>
            </div>
            <Lines data={data} showFields={showFields} onOpen={setOpenCase} />
            <Pages page={page} data={data} onChoose={setPage} />
          </section>
        </>
      )}
      {openCase && <ReportDrawer line={openCase} onClose={() => setOpenCase(null)} />}
    </div>
  );
}

interface MasterFilterProps {
  masters: MasterChoice[];
  filters: Filters;
  onChoose: (changes: Partial<Filters>) => void;
}

function MasterFilter({ masters, filters, onChoose }: MasterFilterProps) {
  const processes = new Map(masters.map((master) => [master.process_id, master.process_name]));
  const shown = masters.filter((master) => !filters.process_id || master.process_id === filters.process_id);
  return (
    <>
      <select
        aria-label="Process"
        className="filter-select"
        value={filters.process_id ?? ''}
        onChange={(event) => onChoose({ process_id: Number(event.target.value) || null, master_id: null })}
      >
        <option value="">All processes</option>
        {[...processes].map(([id, name]) => (
          <option key={id} value={id}>
            {name}
          </option>
        ))}
      </select>
      <select
        aria-label="CPV Master"
        className="filter-select"
        value={filters.master_id ?? ''}
        onChange={(event) => onChoose({ master_id: Number(event.target.value) || null })}
      >
        <option value="">All CPV Masters</option>
        {shown.map((master) => (
          <option key={master.id} value={master.id}>
            {/* Two processes can have a CPV Master with the same name. */}
            {masters.filter((other) => other.name === master.name).length > 1
              ? `${master.process_name} · ${master.name}`
              : master.name}
          </option>
        ))}
      </select>
    </>
  );
}

function ExportMenu({ body, disabled }: { body: object; disabled: boolean }) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function save(format: string) {
    setBusy(true);
    setOpen(false);
    setError('');
    try {
      await download('/reports/cpv/export', { ...body, format });
    } catch (problem) {
      setError(errorMessage(problem));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div
      className="relative flex flex-wrap items-center justify-end gap-3"
      onKeyDown={(event) => event.key === 'Escape' && setOpen(false)}
    >
      {error && <ErrorNote>{error}</ErrorNote>}
      <Button className="button-small" aria-expanded={open} disabled={disabled || busy} onClick={() => setOpen(!open)}>
        <DownloadIcon />
        {busy ? 'Exporting…' : 'Export'} <span aria-hidden="true">▾</span>
      </Button>
      {open && (
        <div className="export-menu" role="group" aria-label="Export as">
          <button type="button" autoFocus onClick={() => void save('xlsx')}>
            Excel (.xlsx)
          </button>
          <button type="button" onClick={() => void save('csv')}>
            CSV (.csv)
          </button>
          <p>Exports every filtered row with all case fields. Masked fields stay masked. The export is logged.</p>
        </div>
      )}
    </div>
  );
}

const TOTALS = [
  ['cases', 'Cases', '#ff1f8f'],
  ['verified', 'Verified', '#00b86b'],
  ['failed', 'Failed — review', '#ff7a00'],
  ['not_successful', 'Call not successful', '#9b5cff'],
  ['dnc_hits', 'DNC hits', '#1a5cff'],
  ['emails_sent', 'Email sent', '#1a5cff'],
  ['tech_errors', 'Tech errors', '#e0193a'],
] as const;

function Totals({ summary }: { summary: ReportData['summary'] }) {
  return (
    <dl aria-label="Summary" className="report-card report-totals">
      {TOTALS.map(([key, label, colour]) => (
        <div key={key}>
          <dt>
            <span className="size-2 flex-none rounded-full" style={{ background: colour }} aria-hidden="true" />
            {label}
          </dt>
          <dd>{count(summary[key])}</dd>
        </div>
      ))}
    </dl>
  );
}

interface LinesProps {
  data: ReportData;
  showFields: boolean;
  onOpen: (line: ReportLine) => void;
}

function Lines({ data, showFields, onOpen }: LinesProps) {
  if (data.lines.length === 0) {
    return <p className="p-8 text-center text-[13px] text-ink-muted">No cases match these filters.</p>;
  }
  const heading = (name: string, className = '') => (
    <th key={name} scope="col" className={className}>
      {name}
    </th>
  );
  return (
    <div className="report-scroll" tabIndex={0} role="region" aria-label="Cases">
      <table className="report-table">
        <thead>
          <tr>
            {heading('Case ID', 'stick')}
            {['Process', 'Inserted', 'Call initiated', 'DNC status', 'Call status', 'Disposition'].map((name) =>
              heading(name),
            )}
            {showFields && (
              <>
                {heading('CPV Master', 'group-start')}
                {['Customer', 'Mobile', 'App ref'].map((name) => heading(name))}
                {data.columns.map((name) => (
                  <th key={`field ${name}`} scope="col">
                    {name}
                  </th>
                ))}
              </>
            )}
            {heading('Attempt 1', 'group-start')}
            {heading('Attempt 2')}
            {heading('Attempt 3')}
            {heading('Email sent', 'group-start')}
            {heading('Email status')}
          </tr>
        </thead>
        <tbody>
          {data.lines.map((line) => (
            <tr key={line.id} onClick={() => onOpen(line)}>
              <th scope="row" className="stick">
                <button
                  type="button"
                  className="text-link"
                  onClick={(event) => {
                    event.stopPropagation();
                    onOpen(line);
                  }}
                >
                  {line.number}
                </button>
              </th>
              <td className="font-semibold">{line.process_name}</td>
              <td>{dayAndTime(line.inserted_at)}</td>
              <td>{dayAndTime(line.called_at)}</td>
              <td>
                <Badge tone={DNC_TONES[line.dnc] ?? 'neutral'}>{line.dnc}</Badge>
              </td>
              <td>{line.call}</td>
              <td>
                {line.disposition ? (
                  <Badge tone={RESULT_TONES[line.disposition] ?? 'neutral'}>{line.disposition}</Badge>
                ) : (
                  '—'
                )}
              </td>
              {showFields && (
                <>
                  <td className="group-start">{line.master_name}</td>
                  <td>{line.name || '—'}</td>
                  <td className="font-mono">{line.mobile || '—'}</td>
                  <td>{line.reference || '—'}</td>
                  {line.values.map((value, index) => (
                    <td key={data.columns[index]}>
                      <div className="cell-value" title={value}>
                        {value || '—'}
                      </div>
                    </td>
                  ))}
                </>
              )}
              {[0, 1, 2].map((index) => {
                const attempt = line.attempts[index];
                return (
                  <td key={index} className={index === 0 ? 'group-start' : ''}>
                    {dayAndTime(attempt?.at)}
                    {attempt && <div className="text-[11px] text-ink-muted">{attempt.result}</div>}
                  </td>
                );
              })}
              <td className="group-start">{dayAndTime(line.email_sent_at)}</td>
              <td>
                <Badge tone={EMAIL_TONES[line.email] ?? 'neutral'}>{line.email}</Badge>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Pages({ page, data, onChoose }: { page: number; data: ReportData; onChoose: (page: number) => void }) {
  const total = data.summary.cases;
  const last = Math.max(0, Math.ceil(total / data.page_size) - 1);
  const first = Math.max(0, Math.min(page - 2, last - 4));
  const numbers = Array.from({ length: Math.min(5, last + 1) }, (_, index) => first + index);
  if (data.lines.length === 0 && page === 0) return null;
  const from = page * data.page_size;
  return (
    <div className="flex flex-wrap items-center justify-between gap-2.5 border-t border-[#e6e9ef] px-4.5 py-3 text-xs text-ink-muted">
      <span>
        Showing {count(from + Math.min(1, data.lines.length))}–{count(from + data.lines.length)} of {count(total)}
      </span>
      {(last > 0 || page > 0) && (
        <nav aria-label="Pages" className="page-buttons">
          <button type="button" aria-label="Previous page" disabled={page === 0} onClick={() => onChoose(page - 1)}>
            ‹
          </button>
          {numbers.map((number) => (
            <button
              key={number}
              type="button"
              aria-label={`Page ${number + 1}`}
              aria-current={number === page ? 'page' : undefined}
              onClick={() => onChoose(number)}
            >
              {number + 1}
            </button>
          ))}
          <button type="button" aria-label="Next page" disabled={page >= last} onClick={() => onChoose(page + 1)}>
            ›
          </button>
        </nav>
      )}
    </div>
  );
}
