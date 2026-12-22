import { useEffect, useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router';

import { Breadcrumb, ErrorNote } from '../components/ui';
import { useLoad } from '../useLoad';
import { CaseDetail } from './CaseDetail';
import { CaseTable, SearchBox, useSearchText } from './CaseTable';
import type { Dates } from './CaseTable';
import { ALL_DAYS, DayRange, wrongOrder } from '../components/DayRange';
import type { Days } from '../components/DayRange';

const DATE_BYS = [
  ['received', 'Received'],
  ['last', 'Last activity'],
  ['booking', 'Booking date'],
] as const;

const FILTERS = [
  ['all', 'All'],
  ['progress', 'In progress'],
  ['success', 'Success'],
  ['review', 'Manual review'],
  ['retry', 'Retrying'],
  ['callback', 'Callback'],
  ['email', 'Email CPV'],
  ['tech', 'Tech error'],
  ['expiring', 'Deleted soon'],
] as const;

interface Tabs {
  name: string;
  process_name: string;
  masters: { id: number; name: string }[];
}

/** The cases of one CPV Master, with the chosen case beside the list. */
export function Cases() {
  const masterId = Number(useParams().id);
  // Another CPV Master starts with an empty search.
  return <MasterCases key={masterId} masterId={masterId} />;
}

function MasterCases({ masterId }: { masterId: number }) {
  const caseId = Number(useParams().caseId) || undefined;
  const { data: tabs, error } = useLoad<Tabs>(`/cases/masters/${masterId}`);
  const [params, setParams] = useSearchParams();
  const { typed, setTyped, text } = useSearchText();
  const [version, setVersion] = useState(0);
  const [by, setBy] = useState<Dates['by']>('received');
  const [days, setDays] = useState<Days>(ALL_DAYS);
  const dates: Dates = { by, from: days.from, to: days.to };
  const [total, setTotal] = useState<number>();
  const navigate = useNavigate();
  const wanted = params.get('status');
  const filter = FILTERS.find(([key]) => key === wanted)?.[0] ?? 'all';
  const close = () => void navigate(`/cpv-masters/${masterId}/cases${filter === 'all' ? '' : `?status=${filter}`}`);

  useEffect(() => {
    if (!caseId) return;
    const onKey = (event: KeyboardEvent) => event.key === 'Escape' && close();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [caseId, filter]);

  const wrongDays = wrongOrder(days);

  if (error) {
    return (
      <div className="page">
        <ErrorNote>{error}</ErrorNote>
        <Link className="text-link" to="/cpv-masters">
          Back to CPV Master
        </Link>
      </div>
    );
  }
  if (!tabs) return null;
  return (
    <div className="page gap-5!">
      <title>{`${tabs.name} cases — Credora CPV`}</title>
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div className="min-w-0">
          <Breadcrumb to="/cpv-masters" parent="CPV Master" current={tabs.process_name} />
          <h1 className="page-title tracking-[1px]">{tabs.name}</h1>
          {tabs.masters.length > 1 && (
            <nav aria-label={`${tabs.process_name} CPV Masters`} className="master-tabs">
              {tabs.masters.map((master) => (
                <Link
                  key={master.id}
                  to={`/cpv-masters/${master.id}/cases`}
                  aria-current={master.id === masterId ? 'page' : undefined}
                >
                  {master.name}
                </Link>
              ))}
            </nav>
          )}
        </div>
        <SearchBox
          label="Search cases"
          placeholder="Search by name, mobile, application ref, agent…"
          value={typed}
          onChange={setTyped}
        />
      </header>

      <div role="group" aria-label="Filter by status" className="flex flex-wrap gap-2">
        {FILTERS.filter(([key]) => key !== 'expiring' || key === filter).map(([key, label]) => (
          <button
            key={key}
            type="button"
            className="chip"
            aria-pressed={key === filter}
            onClick={() => setParams(key === 'all' ? {} : { status: key }, { replace: true })}
          >
            {label}
          </button>
        ))}
      </div>

      <div role="group" aria-label="Filter by date" className="date-bar">
        <span className="date-bar-title">Date</span>
        <div role="radiogroup" aria-label="Which date" className="date-switch">
          {DATE_BYS.map(([key, label]) => (
            <button
              key={key}
              type="button"
              role="radio"
              aria-checked={dates.by === key}
              onClick={() => setBy(key)}
            >
              {label}
            </button>
          ))}
        </div>
        <DayRange days={days} onChange={setDays} />
        <span role="status" className="ml-auto text-[13px] text-ink-muted">
          {wrongDays ? 'The From date is after the To date.' : total === undefined ? '' : `${total} ${total === 1 ? 'case' : 'cases'}`}
        </span>
      </div>

      <section aria-label="Cases" className="card rise min-w-0 overflow-hidden">
        {!wrongDays && (
          <CaseTable
            key={`${filter} ${text} ${dates.by} ${dates.from} ${dates.to}`}
            masterId={masterId}
            filter={filter}
            text={text}
            selected={caseId}
            version={version}
            dates={dates}
            onTotal={setTotal}
            empty={
              text
                ? 'No cases found.'
                : dates.from || dates.to
                  ? 'No cases in these dates.'
                  : filter === 'all'
                    ? 'No cases yet.'
                    : 'No cases with this status.'
            }
          />
        )}
          {text && (
            <p className="border-t border-line px-4 py-3 text-xs text-ink-muted">
              Hidden (masked) values are only found when typed completely.
            </p>
          )}
      </section>

      {caseId && (
        <>
          <div className="case-backdrop" aria-hidden="true" onClick={close} />
          <aside aria-label="Case detail" className="case-panel">
            <CaseDetail key={caseId} caseId={caseId} onChanged={() => setVersion((value) => value + 1)} onClose={close} />
          </aside>
        </>
      )}
    </div>
  );
}
