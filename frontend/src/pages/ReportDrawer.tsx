import { useEffect, useId, useRef } from 'react';
import { createPortal } from 'react-dom';
import { Link } from 'react-router';

import { Badge, ErrorNote } from '../components/ui';
import { dayAndTime } from '../period';
import { useLoad } from '../useLoad';
import type { CaseData } from './CaseDetail';
import { DNC_TONES, EMAIL_TONES, RESULT_TONES } from './reportData';
import type { ReportLine } from './reportData';

/** One case beside the report: all fields, and everything that happened in every round. */
export function ReportDrawer({ line, onClose }: { line: ReportLine; onClose: () => void }) {
  const { data, error } = useLoad<CaseData>(`/cases/${line.id}`);
  const drawer = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  useEffect(() => {
    if (drawer.current && !drawer.current.open) drawer.current.showModal();
  }, []);
  return createPortal(
    <dialog
      ref={drawer}
      aria-labelledby={titleId}
      className="report-drawer"
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      // A click beside the drawer is a click on the dialog itself.
      onClick={(event) => event.target === event.currentTarget && onClose()}
    >
      <div className="flex flex-col gap-4 p-6">
        <header className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="text-xs text-ink-muted">
              {line.process_name} · {line.master_name}
            </div>
            <h2 id={titleId} className="mt-0.5 font-display text-xl font-medium">
              {line.number}
            </h2>
          </div>
          <button type="button" aria-label="Close" className="cursor-pointer p-1.5 text-ink-muted" onClick={onClose}>
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
              <path d="M6 6l12 12M18 6L6 18" />
            </svg>
          </button>
        </header>
        <div className="flex flex-wrap gap-1.5">
          <Badge tone={DNC_TONES[line.dnc] ?? 'neutral'}>DNC: {line.dnc}</Badge>
          {line.disposition && (
            <Badge tone={RESULT_TONES[line.disposition] ?? 'neutral'}>{line.disposition}</Badge>
          )}
          <Badge tone={EMAIL_TONES[line.email] ?? 'neutral'}>Email: {line.email}</Badge>
        </div>
        {error && <ErrorNote>{error}</ErrorNote>}
        {!data && !error && <p className="py-8 text-center text-ink-muted">Loading…</p>}
        {data && (
          <>
            <div>
              <h3 className="field-label mb-2 text-[11px]!">All case fields</h3>
              <dl className="drawer-fields">
                {data.fields.map((field) => (
                  <div key={field.name}>
                    <dt>{field.name}</dt>
                    <dd className={field.masked ? 'font-mono' : ''}>{field.value || '—'}</dd>
                  </div>
                ))}
              </dl>
            </div>
            <div>
              <h3 className="field-label mb-2 text-[11px]!">Timeline</h3>
              <ol>
                {data.history.map((event, index) => (
                  <li key={data.history.length - index} className="history-line">
                    <span className={`history-dot tone-${event.tone}`} aria-hidden="true" />
                    <div className="min-w-0 break-words">
                      <div className="text-[13px] leading-[18px] font-medium">{event.title}</div>
                      <div className="text-[11px] text-ink-muted">
                        {dayAndTime(event.at)} · {event.by}
                      </div>
                    </div>
                  </li>
                ))}
              </ol>
            </div>
          </>
        )}
        <Link to={`/cpv-masters/${line.master_id}/cases/${line.id}`} className="text-link self-start font-display text-[13px]">
          Open in CPV Master →
        </Link>
      </div>
    </dialog>,
    document.body,
  );
}
