import { useState } from 'react';
import { Link } from 'react-router';

import { SearchIcon } from '../components/icons';
import { Badge, ButtonLink, ErrorNote } from '../components/ui';
import { useLoad } from '../useLoad';

export interface EmailApi {
  name: string;
  description: string;
  raw_request: string;
  last_test_at: string | null;
  last_test_ok: boolean | null;
}

export interface Process {
  id: number;
  name: string;
  description: string;
  dnc_enabled: boolean;
  retry_count: number;
  retry_gap_minutes: number;
  /** 1 = Monday to 7 = Sunday */
  calling_days: number[];
  calling_from: string;
  calling_to: string;
  bot_process_id: number | null;
  email_api: EmailApi | null;
  masters: { id: number; name: string }[];
}

export interface ProcessesPage {
  processes: Process[];
  approved_hosts: string[];
  secret_names: string[];
}

export const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

/** [1,2,3,4,5,6] becomes "Mon–Sat"; [1,2,4] becomes "Mon–Tue, Thu". */
export function dayRanges(days: number[]): string {
  const ranges: [number, number][] = [];
  for (const day of days) {
    const last = ranges.at(-1);
    if (last && day === last[1] + 1) last[1] = day;
    else ranges.push([day, day]);
  }
  return ranges
    .map(([from, to]) => (from === to ? DAYS[from - 1] : `${DAYS[from - 1]}–${DAYS[to - 1]}`))
    .join(', ');
}

const callingHours = (process: Process) =>
  process.calling_days.length
    ? `${dayRanges(process.calling_days)} · ${process.calling_from}–${process.calling_to}`
    : 'Not set';

export function EmailApiBadge({ api }: { api: EmailApi | null }) {
  if (!api) return <Badge tone="warning">Not configured</Badge>;
  if (api.last_test_ok === null) return <Badge tone="warning">Not tested</Badge>;
  return api.last_test_ok ? <Badge tone="success">Configured</Badge> : <Badge tone="danger">Last call failed</Badge>;
}

/** "ENBD Cards" inside ENBD is shown as "Cards". */
const shortName = (master: string, process: string) =>
  master.startsWith(`${process} `) ? master.slice(process.length + 1) : master;

export function Processes() {
  const { data, error } = useLoad<ProcessesPage>('/processes');
  const [search, setSearch] = useState('');
  const wanted = search.trim().toLowerCase();
  const shown = data?.processes.filter((process) =>
    `${process.name} ${process.description}`.toLowerCase().includes(wanted),
  );
  return (
    <div className="page">
      <title>Processes — Credora CPV</title>
      <header className="flex flex-wrap items-center justify-between gap-4">
        <h1 className="page-title tracking-[1px]">Processes</h1>
        <ButtonLink to="/processes/new">Create new process</ButtonLink>
      </header>
      {error && <ErrorNote>{error}</ErrorNote>}
      {shown && (
        <section className="card rise overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-4">
            <label className="search-box">
              <SearchIcon />
              <input
                type="search"
                aria-label="Search processes"
                placeholder="Search processes"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
              />
            </label>
            <div className="text-[13px] text-ink-muted">
              {shown.length} {shown.length === 1 ? 'process' : 'processes'}
            </div>
          </div>
          <div className="overflow-x-auto">
            <table className="data-table hover-rows min-w-[900px]">
              <thead>
                <tr>
                  <th scope="col" className="w-[24%]">Process</th>
                  <th scope="col" className="w-[11%]">DNC check</th>
                  <th scope="col" className="w-[9%]">Retries</th>
                  <th scope="col" className="w-[17%]">Calling hours</th>
                  <th scope="col" className="w-[14%]">Email CPV API</th>
                  <th scope="col" className="w-[15%]">CPV Masters</th>
                  <th scope="col" className="w-[10%] text-right">Actions</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((process) => (
                  <Row key={process.id} process={process} />
                ))}
              </tbody>
            </table>
          </div>
          {shown.length === 0 && (
            <p className="px-5 py-8 text-center text-ink-muted">
              {wanted ? 'No process matches your search.' : 'There are no processes yet. Create the first one.'}
            </p>
          )}
        </section>
      )}
    </div>
  );
}

function Row({ process }: { process: Process }) {
  const { masters } = process;
  return (
    <tr>
      <th scope="row" className="font-normal">
        <div className="font-semibold">{process.name}</div>
        <div className="mt-0.5 text-xs text-ink-muted">{process.description}</div>
      </th>
      <td>{process.dnc_enabled ? <Badge tone="success">On</Badge> : <Badge tone="neutral">Off</Badge>}</td>
      <td>{process.retry_count}</td>
      <td>{callingHours(process)}</td>
      <td>
        <EmailApiBadge api={process.email_api} />
      </td>
      <td>
        {masters.length === 0 ? (
          <Link className="text-link" to={`/cpv-masters/new?process=${process.id}`}>
            + Create master
          </Link>
        ) : (
          <>
            <Link className="text-link" to="/cpv-masters">
              {masters.length} {masters.length === 1 ? 'master' : 'masters'}
            </Link>
            <div className="mt-0.5 text-xs text-ink-muted">
              {masters.map((master) => shortName(master.name, process.name)).join(' · ')}
            </div>
          </>
        )}
      </td>
      <td className="text-right">
        <Link className="text-link" to={`/processes/${process.id}`} aria-label={`Edit ${process.name}`}>
          Edit
        </Link>
      </td>
    </tr>
  );
}
