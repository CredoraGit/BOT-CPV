import { Link } from 'react-router';

import { useAuth } from '../auth';
import { SmallLockIcon } from '../components/icons';
import { Badge, ButtonLink, ErrorNote } from '../components/ui';
import { useLoad } from '../useLoad';
import { MyMasters } from './MyMasters';

export type FieldType = 'TEXT' | 'MOBILE' | 'EMAIL' | 'CUSTOMER_NAME' | 'REFERENCE';

export interface MasterField {
  name: string;
  type: FieldType;
  masked: boolean;
}

export interface BotSettings {
  bot_campaign_id: number | null;
  bot_file_name: string | null;
  /** Names of the fields that fill these values of a call. */
  bot_card_name_field: string | null;
  bot_sales_agent_field: string | null;
  bot_agent_code_field: string | null;
}

export interface Master extends BotSettings {
  id: number;
  process_id: number;
  process_name: string;
  name: string;
  description: string;
  fields: MasterField[];
  cases_today: number;
  cases_to_review: number;
  last_case_at: string | null;
  no_calls_because: string | null;
  no_emails_because: string | null;
}

export interface MastersPage {
  masters: Master[];
  processes: { id: number; name: string; master_count: number }[];
  /** Cases that stopped because another system failed. */
  tech_errors: number;
}

export function plural(count: number, word: string): string {
  return `${count} ${word}${count === 1 ? '' : 's'}`;
}

/** "2 min ago", "3 h ago" or "5 days ago". */
export function timeAgo(time: string, now = Date.now()): string {
  const minutes = Math.max(0, Math.floor((now - Date.parse(time)) / 60_000));
  if (minutes < 1) return 'just now';
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.floor(hours / 24);
  return days === 1 ? '1 day ago' : `${days} days ago`;
}

function ReviewBadge({ master }: { master: Master }) {
  if (!master.last_case_at) return <span className="text-ink-muted">–</span>;
  if (master.cases_to_review === 0) return <Badge tone="success">All clear</Badge>;
  return <Badge tone="warning">{master.cases_to_review} pending</Badge>;
}

const SAMPLE = {
  process: 'ENBD',
  cpv_master: 'ENBD Cards',
  submission_id: '1042',
  'Customer Name': 'Sample Customer',
  'Mobile Number': '05XXXXXXXX',
  'Customer Email': 'customer@example.com',
  'Application Ref': 'APP-000123',
  Product: 'Platinum Card',
  'Agent Code': 'AG-0457',
};

export function CpvMasters() {
  return useAuth().user.is_admin ? <AdminList /> : <MyMasters />;
}

function AdminList() {
  const { data, error } = useLoad<MastersPage>('/cpv-masters');
  return (
    <div className="page">
      <title>CPV Master — Credora CPV</title>
      <header className="flex flex-wrap items-center justify-between gap-4">
        <h1 className="page-title tracking-[1px]">CPV Master</h1>
        <ButtonLink to="/cpv-masters/new">Create CPV Master</ButtonLink>
      </header>
      {error && <ErrorNote>{error}</ErrorNote>}
      {data && data.tech_errors > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-md bg-danger-soft px-4 py-3 text-danger">
          <span className="text-[13px]">
            <strong>{plural(data.tech_errors, 'case')}</strong> stopped because another system failed. Re-initiate them when
            the problem is solved.
          </span>
          <Link className="text-link" to="/tech-errors">
            Tech errors
          </Link>
        </div>
      )}
      {data && (
        <div className="flex flex-wrap items-start gap-6">
          <section className="card rise min-w-0 flex-[3_1_560px] overflow-x-auto">
            <MasterTable masters={data.masters} />
          </section>
          <InboundCard />
        </div>
      )}
    </div>
  );
}

function MasterTable({ masters }: { masters: Master[] }) {
  if (masters.length === 0) {
    return (
      <p className="px-5 py-8 text-center text-ink-muted">
        There are no CPV Masters yet. Create one for each product, such as ENBD Cards.
      </p>
    );
  }
  return (
    <table className="data-table hover-rows min-w-[640px]">
      <thead>
        <tr>
          <th scope="col" className="w-[28%]">CPV Master</th>
          <th scope="col" className="w-[16%]">Process</th>
          <th scope="col" className="w-[10%] text-right">Fields</th>
          <th scope="col" className="w-[11%] text-right">Masked</th>
          <th scope="col" className="w-[10%] text-right">Today</th>
          <th scope="col" className="w-[13%]">Review</th>
          <th scope="col" className="w-[12%] text-right">Actions</th>
        </tr>
      </thead>
      <tbody>
        {masters.map((master) => (
          <tr key={master.id}>
            <th scope="row" className="font-normal">
              <div className="font-semibold">{master.name}</div>
              <div className="mt-0.5 text-xs text-ink-muted">
                {master.last_case_at ? `Last case ${timeAgo(master.last_case_at)}` : 'No cases yet'}
              </div>
              {master.no_calls_because && (
                <div className="mt-0.5 text-xs font-medium text-warning">No calls: {master.no_calls_because}</div>
              )}
              {master.no_emails_because && (
                <div className="mt-0.5 text-xs font-medium text-warning">No emails: {master.no_emails_because}</div>
              )}
            </th>
            <td>
              <Badge tone="brand">{master.process_name}</Badge>
            </td>
            <td className="text-right">{master.fields.length}</td>
            <td className="text-right">{master.fields.filter((field) => field.masked).length}</td>
            <td className="text-right">{master.cases_today}</td>
            <td>
              <ReviewBadge master={master} />
            </td>
            <td className="text-right whitespace-nowrap">
              <Link className="text-link mr-4" to={`/cpv-masters/${master.id}/cases`} aria-label={`Cases of ${master.name}`}>
                Cases
              </Link>
              <Link className="text-link" to={`/cpv-masters/${master.id}`} aria-label={`Edit ${master.name}`}>
                Edit
              </Link>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function InboundCard() {
  return (
    <aside className="card rise flex min-w-0 flex-[1_1_300px] flex-col gap-3 p-5">
      <h2 className="section-title">Inbound case API</h2>
      <p className="text-[13px] leading-[18px] text-ink-muted">
        One endpoint for all masters. Power Automate sends <strong>process</strong>, <strong>cpv_master</strong> and{' '}
        <strong>submission_id</strong> plus the master&apos;s field names; the case lands in that CPV Master.
      </p>
      <div className="endpoint">POST /api/v1/cases</div>
      <pre className="code-block p-3">{JSON.stringify(SAMPLE, null, 2)}</pre>
      <div className="flex items-center gap-2 text-xs text-ink-muted">
        <SmallLockIcon />
        <span>
          Header <span className="font-mono">X-API-Key</span> · key managed by IT
        </span>
      </div>
    </aside>
  );
}
