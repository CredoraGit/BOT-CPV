import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router';

import { api, errorMessage } from '../api';
import { Badge, Breadcrumb, Button, Dialog, ErrorNote } from '../components/ui';
import { useLoad } from '../useLoad';
import { plural, timeAgo } from './CpvMasters';

interface Group {
  process_id: number;
  process_name: string;
  api: 'DNC' | 'BOT' | 'EMAIL';
  api_name: string;
  count: number;
  maybe_contacted: number;
}

interface FailedCase {
  id: number;
  number: string;
  process_name: string;
  master_name: string;
  reason: string;
  failed_since: string;
  maybe_contacted: boolean;
  result_arrived_late: boolean;
  master_id: number;
}

interface Page {
  total: number;
  groups: Group[];
  cases: FailedCase[];
  alerts_ready: boolean;
}

type ItemChoice = Pick<FailedCase, 'id' | 'number' | 'maybe_contacted'>;
type Choice = { group: Group } | { item: ItemChoice };

/** For Admins. The same cases are also on the Cases screen. */
export function TechErrors() {
  const { data, error, reload } = useLoad<Page>('/tech-errors');
  const [choice, setChoice] = useState<Choice | null>(null);
  const [done, setDone] = useState('');
  const message = useRef<HTMLParagraphElement>(null);
  // The list gets shorter, which can move the message out of view.
  useEffect(() => {
    if (done) message.current?.focus();
  }, [done, data]);
  const choose = (value: Choice) => {
    setDone('');
    setChoice(value);
  };

  return (
    <div className="page">
      <title>Tech errors — Credora CPV</title>
      <header>
        <Breadcrumb to="/cpv-masters" parent="CPV Master" current="Tech errors" />
        <h1 className="page-title tracking-[1px]">Tech errors</h1>
        <p className="mt-1.5 max-w-[720px] text-[13px] leading-[18px] text-ink-muted">
          These cases stopped because the DNC check, the calling system or the email service failed. They continue only
          when you re-initiate them, so first check that the problem is solved.
        </p>
      </header>
      {error && <ErrorNote>{error}</ErrorNote>}
      {done && (
        <p ref={message} tabIndex={-1} role="status" className="outline-none rounded-md bg-success-soft px-3.5 py-3 text-[13px] text-success">
          {done}
        </p>
      )}
      {data && !data.alerts_ready && (
        <p className="rounded-md bg-warning-soft px-3.5 py-3 text-[13px] text-warning">
          Alert emails to IT are not set up yet. IT must fill in the SMTP settings in .env.
        </p>
      )}
      {data?.total === 0 && (
        <p className="card px-5 py-8 text-center text-ink-muted">There are no tech errors.</p>
      )}
      {data && data.total > 0 && (
        <>
          <GroupTable groups={data.groups} onRestart={(group) => choose({ group })} />
          <CaseTable cases={data.cases} total={data.total} onRestart={(item) => choose({ item })} />
        </>
      )}
      {choice && (
        <ConfirmDialog
          choice={choice}
          onClose={() => setChoice(null)}
          onDone={(text) => {
            setChoice(null);
            setDone(text);
            reload();
          }}
        />
      )}
    </div>
  );
}

function GroupTable({ groups, onRestart }: { groups: Group[]; onRestart: (group: Group) => void }) {
  return (
    <section className="card rise overflow-x-auto">
      <table className="data-table min-w-[560px]">
        <thead>
          <tr>
            <th scope="col">Process</th>
            <th scope="col">Failed step</th>
            <th scope="col" className="text-right">Cases</th>
            <th scope="col" className="text-right">Maybe contacted</th>
            <th scope="col" className="text-right">Actions</th>
          </tr>
        </thead>
        <tbody>
          {groups.map((group) => (
            <tr key={`${group.process_id} ${group.api}`}>
              <td>
                <Badge tone="brand">{group.process_name}</Badge>
              </td>
              <td className="font-semibold">{group.api_name}</td>
              <td className="text-right">{group.count}</td>
              <td className="text-right">{group.maybe_contacted}</td>
              <td className="text-right">
                <button
                  type="button"
                  className="text-link"
                  aria-label={`Re-initiate all: ${group.process_name}, ${group.api_name}`}
                  onClick={() => onRestart(group)}
                >
                  Re-initiate all
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

interface CaseTableProps {
  cases: FailedCase[];
  total: number;
  onRestart: (item: FailedCase) => void;
}

function CaseTable({ cases, total, onRestart }: CaseTableProps) {
  return (
    <section className="card rise overflow-x-auto">
      {total > cases.length && (
        <p className="px-4 py-3 text-xs text-ink-muted">
          The newest {cases.length} of {total} cases.
        </p>
      )}
      <table className="data-table hover-rows min-w-[600px]">
        <thead>
          <tr>
            <th scope="col">Case</th>
            <th scope="col">CPV Master</th>
            <th scope="col">What happened</th>
            <th scope="col">Since</th>
            <th scope="col" className="text-right">Actions</th>
          </tr>
        </thead>
        <tbody>
          {cases.map((item) => (
            <tr key={item.id}>
              <th scope="row" className="whitespace-nowrap">
                <Link className="text-link" to={`/cpv-masters/${item.master_id}/cases/${item.id}?status=tech`}>
                  {item.number}
                </Link>
              </th>
              <td>
                {item.master_name}
                <div className="text-xs text-ink-muted">{item.process_name}</div>
              </td>
              <td>
                {item.reason}
                {item.result_arrived_late && (
                  <div className="mt-0.5 text-xs text-ink-muted">The call result arrived later and will be used.</div>
                )}
                {item.maybe_contacted && (
                  <div className="mt-0.5 text-xs font-medium text-warning">Customer may already have been contacted</div>
                )}
              </td>
              <td className="whitespace-nowrap">{timeAgo(item.failed_since)}</td>
              <td className="text-right">
                <button
                  type="button"
                  className="text-link"
                  aria-label={`Re-initiate ${item.number}`}
                  onClick={() => onRestart(item)}
                >
                  Re-initiate
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

interface ConfirmProps {
  choice: Choice;
  onClose: () => void;
  onDone: (message: string) => void;
}

export function ConfirmDialog({ choice, onClose, onDone }: ConfirmProps) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const group = 'group' in choice ? choice.group : null;
  const item = 'item' in choice ? choice.item : null;
  const warning = group
    ? group.maybe_contacted > 0 &&
      `${plural(group.maybe_contacted, 'customer')} may already have been contacted and could be contacted again.`
    : item?.maybe_contacted &&
      'The customer may already have been contacted and could be contacted again.';

  const restart = async () => {
    setBusy(true);
    setError('');
    try {
      const { restarted } = group
        ? await api<{ restarted: number }>('POST', '/tech-errors/restart', {
            body: { process_id: group.process_id, api: group.api },
          })
        : await api<{ restarted: number }>('POST', `/tech-errors/cases/${item!.id}/restart`);
      onDone(`${plural(restarted, 'case')} re-initiated.`);
    } catch (problem) {
      setError(errorMessage(problem));
      setBusy(false);
    }
  };

  return (
    <Dialog title={group ? `Re-initiate ${plural(group.count, 'case')}?` : `Re-initiate ${item!.number}?`} onClose={onClose}>
      <div className="flex flex-col gap-4">
        <p className="text-[13px] leading-[18px]">
          {group
            ? `All ${group.process_name} cases that stopped at the step “${group.api_name}” continue from that step.`
            : 'The case continues from the step that failed.'}{' '}
          Calls are placed inside calling hours and within the call limit only.
        </p>
        {warning && <p className="rounded-md bg-warning-soft px-3.5 py-3 text-[13px] text-warning">{warning}</p>}
        {error && <ErrorNote>{error}</ErrorNote>}
        <div className="flex justify-end gap-3">
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button disabled={busy} onClick={() => void restart()}>
            {busy ? 'Re-initiating…' : 'Re-initiate'}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}
