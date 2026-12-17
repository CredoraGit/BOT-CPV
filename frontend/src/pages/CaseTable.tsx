import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router';

import { SearchIcon } from '../components/icons';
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
}

interface CaseList {
  total: number;
  page_size: number;
  cases: CaseRow[];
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
}

/** One page of cases. Give it a new `key` for another search, so it starts at the first page. */
export function CaseTable({ masterId, filter = 'all', text, selected, version, empty }: CasesProps) {
  const [page, setPage] = useState(0);
  const { data, error, reload } = useLoad<CaseList>('/cases/search', {
    body: { master_id: masterId ?? null, filter, text, page },
    every: REFRESH,
  });
  useEffect(() => {
    if (version) reload();
    // Only when a case was changed.
  }, [version]);
  const navigate = useNavigate();
  if (error) return <div className="p-4"><ErrorNote>{error}</ErrorNote></div>;
  if (!data) return <p className="p-8 text-center text-ink-muted">Loading…</p>;
  if (data.cases.length === 0 && page === 0) return <p className="p-8 text-center text-ink-muted">{empty}</p>;

  const address = (row: CaseRow) => `/cpv-masters/${row.master_id}/cases/${row.id}${filter === 'all' ? '' : `?status=${filter}`}`;
  const first = page * data.page_size + 1;
  return (
    <>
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
