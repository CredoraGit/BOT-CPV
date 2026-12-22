import { useEffect, useState } from 'react';
import type { ReactNode } from 'react';
import { Link, useNavigate } from 'react-router';

import { SearchIcon, SmallLockIcon } from '../components/icons';
import { Badge, Button, ErrorNote } from '../components/ui';
import type { Tone } from '../components/ui';
import { useLoad } from '../useLoad';

export const REFRESH = 30_000;

export interface Status {
  label: string;
  tone: Tone;
}

export interface CaseRow {
  id: number;
  number: string;
  master_id: number;
  master_name: string;
  process_name: string;
  name: string;
  reference: string;
  mobile: string;
  status: Status;
  updated_at: string;
  received_at: string;
  last_activity_at: string;
  /** Every field of the CPV Master, in the order of `columns`. Hidden values are masked. */
  values: string[];
  booking: 'none' | 'valid' | 'invalid';
  aging: Aging | null;
}

export interface Aging {
  days: number;
  closed: boolean;
}

export interface Column {
  name: string;
  type: string;
  masked: boolean;
}

interface CaseList {
  total: number;
  page_size: number;
  cases: CaseRow[];
  /** Only for the cases of one CPV Master. */
  columns: Column[] | null;
}

/** The date filter (plan v2.5): which date, and Dubai days as YYYY-MM-DD, both included. */
export interface Dates {
  by: 'received' | 'last' | 'booking';
  from: string;
  to: string;
}

/** Days since the booking date (plan v2.5). */
export function agingText({ days, closed }: Aging): string {
  const text = days === 0 ? 'Today' : days === 1 ? '1 day' : `${days} days`;
  return closed ? `${text} · closed` : text;
}

export function agingTone({ days, closed }: Aging): string {
  if (closed) return 'aging-closed';
  return days >= 8 ? 'aging-late' : days >= 4 ? 'aging-due' : 'aging-new';
}

/** "26 Dec 2026" for a valid booking date. */
function longDate(value: string): string {
  const date = new Date(`${value}T00:00:00Z`);
  return new Intl.DateTimeFormat('en-GB', { timeZone: 'UTC', day: 'numeric', month: 'short', year: 'numeric' }).format(date);
}

/** "10:18" for today, "16 Dec, 10:18" for other days. Always Dubai time. */
export function shortTime(time: string, now = new Date()): string {
  const date = new Date(time);
  const part = (options: Intl.DateTimeFormatOptions, value = date) =>
    new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Dubai', ...options }).format(value);
  const clock = part({ hour: '2-digit', minute: '2-digit' });
  const day = { day: 'numeric', month: 'short' } as const;
  return part(day) === part(day, now) ? clock : `${part(day)}, ${clock}`;
}

/** The text in the search box, and the same text once typing has stopped. */
export function useSearchText() {
  const [typed, setTyped] = useState('');
  const [text, setText] = useState('');
  useEffect(() => {
    const timer = setTimeout(() => setText(typed.trim()), 300);
    return () => clearTimeout(timer);
  }, [typed]);
  return { typed, setTyped, text };
}

interface SearchBoxProps {
  label: string;
  placeholder: string;
  value: string;
  onChange: (text: string) => void;
}

export function SearchBox({ label, placeholder, value, onChange }: SearchBoxProps) {
  return (
    <label className="search-box case-search">
      <SearchIcon />
      <input
        type="search"
        aria-label={label}
        placeholder={placeholder}
        maxLength={200}
        autoComplete="off"
        value={value}
        onChange={(event) => onChange(event.target.value)}
      />
    </label>
  );
}

interface CasesProps {
  masterId?: number;
  filter?: string;
  text: string;
  selected?: number;
  /** Changes when a case was changed here, so the list is loaded again. */
  version?: number;
  /** Shown when nothing was found. */
  empty: string;
  dates?: Dates;
  /** Told how many cases were found. */
  onTotal?: (total: number) => void;
}

/** One page of cases. Give it a new `key` for another search, so it starts at the first page. */
export function CaseTable({ masterId, filter = 'all', text, selected, version, empty, dates, onTotal }: CasesProps) {
  const [page, setPage] = useState(0);
  const range = dates ? { date_by: dates.by, date_from: dates.from || null, date_to: dates.to || null } : {};
  const { data, error, reload } = useLoad<CaseList>('/cases/search', {
    body: { master_id: masterId ?? null, filter, text, page, ...range },
    every: REFRESH,
  });
  useEffect(() => {
    if (version) reload();
    // Only when a case was changed.
  }, [version]);
  useEffect(() => {
    if (data) onTotal?.(data.total);
  }, [data?.total]);
  const navigate = useNavigate();
  if (error) return <div className="p-4"><ErrorNote>{error}</ErrorNote></div>;
  if (!data) return <p className="p-8 text-center text-ink-muted">Loading…</p>;
  if (data.cases.length === 0 && page === 0) return <p className="p-8 text-center text-ink-muted">{empty}</p>;

  const address = (row: CaseRow) => `/cpv-masters/${row.master_id}/cases/${row.id}${filter === 'all' ? '' : `?status=${filter}`}`;
  const first = page * data.page_size + 1;
  const caseLink = (row: CaseRow) => (
    <Link
      className="text-link"
      to={address(row)}
      aria-current={row.id === selected || undefined}
      onClick={(event) => event.stopPropagation()}
    >
      {row.number}
    </Link>
  );
  return (
    <>
      {data.columns ? (
        <WideTable columns={data.columns} rows={data.cases} selected={selected} caseLink={caseLink} open={(row) => void navigate(address(row))} />
      ) : (
      <div className="overflow-x-auto">
        <table className="data-table hover-rows case-table min-[761px]:min-w-[620px]">
          <thead>
            <tr>
              <th scope="col">Case</th>
              <th scope="col">Customer</th>
              <th scope="col" className="max-[760px]:hidden">Mobile</th>
              <th scope="col">Status</th>
              <th scope="col" className="max-[760px]:hidden">Updated</th>
            </tr>
          </thead>
          <tbody>
            {data.cases.map((row) => (
              <tr
                key={row.id}
                className={row.id === selected ? 'is-selected' : ''}
                onClick={() => void navigate(address(row))}
              >
                <th scope="row" className="whitespace-nowrap">
                  <Link
                    className="text-link"
                    to={address(row)}
                    aria-current={row.id === selected || undefined}
                    onClick={(event) => event.stopPropagation()}
                  >
                    {row.number}
                  </Link>
                  {masterId === undefined && (
                    <div className="text-xs font-normal text-ink-muted">{row.master_name}</div>
                  )}
                </th>
                <td className="break-words">
                  <div className="font-semibold">{row.name || '–'}</div>
                  <div className="text-xs text-ink-muted">{row.reference}</div>
                </td>
                <td className="whitespace-nowrap max-[760px]:hidden">{row.mobile || '–'}</td>
                <td>
                  <Badge tone={row.status.tone}>{row.status.label}</Badge>
                </td>
                <td className="whitespace-nowrap text-ink-muted max-[760px]:hidden">{shortTime(row.updated_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      )}
      {(data.total > data.page_size || page > 0) && (
        <div className="flex flex-wrap items-center justify-end gap-3 border-t border-line px-4 py-3 text-[13px] text-ink-muted">
          <span role="status">
            {data.cases.length === 0 ? 'No more cases' : `${first}–${first + data.cases.length - 1}`} of {data.total}
          </span>
          <Button variant="secondary" className="button-small" disabled={page === 0} onClick={() => setPage(page - 1)}>
            Previous
          </Button>
          <Button
            variant="secondary"
            className="button-small"
            disabled={(page + 1) * data.page_size >= data.total}
            onClick={() => setPage(page + 1)}
          >
            Next
          </Button>
        </div>
      )}
    </>
  );
}

interface WideProps {
  columns: Column[];
  rows: CaseRow[];
  selected?: number;
  caseLink: (row: CaseRow) => ReactNode;
  open: (row: CaseRow) => void;
}

/** The cases of one CPV Master with every field (plan v2.5). Scrolls sideways; the case stays. */
function WideTable({ columns, rows, selected, caseLink, open }: WideProps) {
  const booking = columns.findIndex((column) => column.type === 'BOOKING_DATE');
  const cell = (row: CaseRow, index: number) => {
    const value = row.values[index] ?? '';
    const column = columns[index];
    if (index === booking && !column?.masked && value && row.booking !== 'none') {
      return row.booking === 'valid' ? longDate(value) : <span className="text-danger">{value} · not valid</span>;
    }
    if (column?.type === 'CUSTOMER_NAME') return <span className="font-semibold">{value || '–'}</span>;
    if (column?.type === 'REFERENCE') return <span className="font-mono">{value || '–'}</span>;
    return value || '–';
  };
  return (
    <>
      <div className="overflow-x-auto">
        <table className="data-table hover-rows case-table wide-cases">
          <thead>
            <tr>
              <th scope="col" className="stick">Case</th>
              <th scope="col">CPV status</th>
              {columns.map((column) => (
                <th key={column.name} scope="col">
                  {column.name}
                  {column.masked && (
                    <span className="ml-1 inline-block align-[-2px]" title="Masked" aria-label="masked">
                      <SmallLockIcon />
                    </span>
                  )}
                </th>
              ))}
              <th scope="col" className="text-right">Aging</th>
              <th scope="col">Received</th>
              <th scope="col">Last activity</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.id} className={row.id === selected ? 'is-selected' : ''} onClick={() => open(row)}>
                <th scope="row" className="stick">{caseLink(row)}</th>
                <td>
                  <Badge tone={row.status.tone}>{row.status.label}</Badge>
                </td>
                {columns.map((column, index) => (
                  <td key={column.name}>{cell(row, index)}</td>
                ))}
                <td className="text-right">
                  {row.aging ? (
                    <span
                      className={`aging ${agingTone(row.aging)}`}
                      title={row.aging.closed ? 'Stopped on the day the case finished.' : 'Counting until the case finishes.'}
                    >
                      {agingText(row.aging)}
                    </span>
                  ) : (
                    <span className="text-ink-muted" title={row.booking === 'invalid' ? 'The booking date is not valid, so there is no aging.' : 'No booking date.'}>
                      —
                    </span>
                  )}
                </td>
                <td className="text-ink-muted">{shortTime(row.received_at)}</td>
                <td className="text-ink-muted">{shortTime(row.last_activity_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {rows.length > 0 && (
        <div className="aging-legend">
          <span>Aging: days since the booking date; it stops on the day the case finished.</span>
          <span><i className="aging-new" /> 0–3 days</span>
          <span><i className="aging-due" /> 4–7 days</span>
          <span><i className="aging-late" /> 8 days or more</span>
          <span>Scroll sideways for every field.</span>
        </div>
      )}
    </>
  );
}
