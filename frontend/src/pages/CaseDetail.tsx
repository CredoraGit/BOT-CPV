import { useId, useState } from 'react';

import { api, errorMessage } from '../api';
import { useAuth } from '../auth';
import { ChevronIcon, HistoryIcon } from '../components/icons';
import { Badge, Button, ErrorNote, TextArea } from '../components/ui';
import type { Tone } from '../components/ui';
import { useLoad } from '../useLoad';
import { REFRESH, shortTime } from './CaseTable';
import type { Status } from './CaseTable';
import { ConfirmDialog } from './TechErrors';

interface CaseField {
  name: string;
  value: string;
  masked: boolean;
  editable: boolean;
}

interface HistoryLine {
  at: string;
  by: string;
  title: string;
  tone: Tone;
  notes: string[];
  edits: { field: string; old: string; new: string }[];
  comment: string | null;
}

interface CallLine {
  number: number;
  at: string;
  result: string;
  tag: string;
  tone: Tone;
}

export interface CaseData {
  id: number;
  number: string;
  master_id: number;
  name: string;
  reference: string;
  status: Status;
  in_review: boolean;
  round_no: number;
  max_reinitiations: number;
  not_allowed_because: string | null;
  needs_admin_for_masked: boolean;
  tech_error: { reason: string; maybe_contacted: boolean } | null;
  failure_reason: string | null;
  fields: CaseField[];
  calls: { lines: CallLine[]; retries: string };
  callback: { at: string; note: string | null; outside_hours: boolean } | null;
  transcript: string | null;
  history: HistoryLine[];
}

interface DetailProps {
  caseId: number;
  onChanged: () => void;
  /** Closes the panel the case slides in on. */
  onClose?: () => void;
}

export function CaseDetail({ caseId, onChanged, onClose }: DetailProps) {
  const { data, error, reload } = useLoad<CaseData>(`/cases/${caseId}`, { every: REFRESH });
  const [historyOpen, setHistoryOpen] = useState(false);
  const [done, setDone] = useState('');
  if (error) return <ErrorNote>{error}</ErrorNote>;
  if (!data) return <p className="py-8 text-center text-ink-muted">Loading…</p>;

  const changed = (message: string) => {
    setDone(message);
    setHistoryOpen(true);
    reload();
    onChanged();
  };
  return (
    <>
      <header className="relative flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="text-xs text-ink-muted">{[data.number, data.reference].filter(Boolean).join(' · ')}</div>
          <h2 className="mt-0.5 mb-2 font-display text-xl leading-[26px] font-medium break-words">
            {data.name || 'No name'}
          </h2>
          <Badge tone={data.status.tone}>{data.status.label}</Badge>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <History lines={data.history} open={historyOpen} onToggle={setHistoryOpen} />
          {onClose && (
            <button type="button" className="panel-close" aria-label="Close case" onClick={onClose}>
              ×
            </button>
          )}
        </div>
      </header>

      {done && (
        <p role="status" className="rounded-md bg-success-soft px-3.5 py-3 text-[13px] text-success">
          {done}
        </p>
      )}
      {data.failure_reason && (
        <p className="rounded-md bg-danger-soft px-3.5 py-3 text-[13px] leading-[18px] break-words text-danger">
          <strong>Failure reason (bot):</strong> {data.failure_reason}
        </p>
      )}
      {data.callback && <CallbackNote callback={data.callback} />}
      {/* A new round starts with an empty form. */}
      <Corrections key={data.round_no} data={data} onDone={() => changed('The call was re-initiated.')} />
      {data.tech_error && <TechError data={data} onDone={changed} />}
    </>
  );
}

/** Plan v2.4, section 2.11. */
function CallbackNote({ callback }: { callback: NonNullable<CaseData['callback']> }) {
  return (
    <div role="note" className="flex items-start gap-2.5 rounded-md bg-[#efe7fb] px-3.5 py-3 text-[13px] leading-[18px] text-[#4b2385]">
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true" className="mt-px flex-none">
        <rect x="3" y="5" width="18" height="16" rx="2" />
        <path d="M3 10h18M8 3v4M16 3v4M12 14v3l2 1" />
      </svg>
      <div className="min-w-0 break-words">
        <strong>Callback scheduled: {longTime(callback.at)}</strong>
        <br />
        At the customer's request.
        {callback.note && <> “{callback.note}”</>}
        {callback.outside_hours && (
          <> This is outside calling hours: allowed because the customer asked for this time.</>
        )}{' '}
        The DNC check runs again before the call.
      </div>
    </div>
  );
}

const longTime = (at: string) =>
  new Date(at).toLocaleString('en-GB', {
    timeZone: 'Asia/Dubai',
    weekday: 'short',
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });

function Calls({ calls }: { calls: CaseData['calls'] }) {
  return (
    <div>
      <div className="mb-1.5 flex items-baseline justify-between gap-3">
        <h3 className="field-label">Calls</h3>
        <span className="text-xs text-ink-muted">{calls.retries}</span>
      </div>
      {calls.lines.length === 0 ? (
        <p className="text-[13px] text-ink-muted">No calls yet.</p>
      ) : (
        <ol className="call-list">
          {calls.lines.map((line) => (
            <li key={line.number}>
              <span className="font-semibold text-ink-muted">{line.number}</span>
              <span className="text-ink-muted">{shortTime(line.at)}</span>
              <span className="min-w-0 break-words">{line.result}</span>
              <Badge tone={line.tone}>{line.tag}</Badge>
            </li>
          ))}
        </ol>
      )}
      <p className="mt-1.5 text-[11px] leading-4 text-ink-muted">
        Answered, no answer or busy is shown from phase 2, when the dialer sends it.
      </p>
    </div>
  );
}

function History({ lines, open, onToggle }: { lines: HistoryLine[]; open: boolean; onToggle: (open: boolean) => void }) {
  const id = useId();
  return (
    <div
      className="flex-none"
      onKeyDown={(event) => {
        if (event.key === 'Escape') onToggle(false);
      }}
    >
      <button
        type="button"
        className="history-button"
        aria-expanded={open}
        aria-controls={id}
        onClick={() => onToggle(!open)}
      >
        <HistoryIcon />
        History
        <ChevronIcon />
      </button>
      {open && (
        <section id={id} aria-label="History" className="history-panel">
          <h3 className="field-label mb-3">All events on this case</h3>
          <ol>
            {lines.map((line, index) => (
              <li key={lines.length - index} className="history-line">
                <span className={`history-dot tone-${line.tone}`} aria-hidden="true" />
                <div className="min-w-0 break-words">
                  <div className="text-[13px] leading-[18px] font-semibold">{line.title}</div>
                  <div className="text-xs text-ink-muted">
                    {shortTime(line.at)} · {line.by}
                  </div>
                  {line.notes.map((note) => (
                    <div key={note} className="mt-1 text-xs">
                      {note}
                    </div>
                  ))}
                  {line.edits.map((edit) => (
                    <div key={edit.field} className="mt-1 text-xs">
                      <strong>{edit.field}:</strong> {edit.old || '(empty)'} → {edit.new || '(empty)'}
                    </div>
                  ))}
                  {line.comment && <div className="mt-1 text-xs whitespace-pre-line">“{line.comment}”</div>}
                </div>
              </li>
            ))}
          </ol>
        </section>
      )}
    </div>
  );
}

/** The fields, the transcript, and the form to correct a case in manual review. */
function Corrections({ data, onDone }: { data: CaseData; onDone: () => void }) {
  // Only what was typed, so an automatic refresh never overwrites it.
  const [changes, setChanges] = useState<Record<string, string>>({});
  const [comment, setComment] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const reinitiate = async () => {
    setBusy(true);
    setError('');
    try {
      await api('POST', `/cases/${data.id}/reinitiate`, {
        body: { round_no: data.round_no, values: changes, comment },
      });
      onDone();
    } catch (problem) {
      setError(errorMessage(problem));
      setBusy(false);
    }
  };

  return (
    <form
      className="flex flex-col gap-4"
      onSubmit={(event) => {
        event.preventDefault();
        void reinitiate();
      }}
    >
      <div className="case-fields">
        {data.fields.map((field) => (
          <FieldBox
            key={field.name}
            field={field}
            value={(field.editable ? changes[field.name] : undefined) ?? field.value}
            onChange={(value) => setChanges({ ...changes, [field.name]: value })}
          />
        ))}
      </div>
      {data.needs_admin_for_masked && (
        <p className="text-xs text-ink-muted">Ask an Admin to correct masked fields.</p>
      )}
      <Calls calls={data.calls} />
      <div>
        <h3 className="field-label mb-1.5">Call transcript</h3>
        {/* Can be scrolled with the keyboard. */}
        <div className="transcript" tabIndex={data.transcript ? 0 : undefined} role="group" aria-label="Call transcript">
          {data.transcript ?? <span className="text-ink-muted">No transcript yet.</span>}
        </div>
      </div>
      {data.in_review && (
        <div className="flex flex-col gap-3 border-t border-line pt-4">
          {data.not_allowed_because ? (
            <p className="rounded-md bg-warning-soft px-3.5 py-3 text-[13px] text-warning">{data.not_allowed_because}</p>
          ) : (
            <>
              <TextArea
                label="What did you fix?"
                star
                required
                rows={2}
                maxLength={1000}
                value={comment}
                onChange={(event) => setComment(event.target.value)}
              />
              {error && <ErrorNote>{error}</ErrorNote>}
              <Button type="submit" disabled={busy || !comment.trim()}>
                {busy ? 'Re-initiating…' : 'Re-initiate call'}
              </Button>
              <p className="text-xs text-ink-muted">
                The case re-enters the flow: calling hours, retries and the Email CPV fallback apply. Re-initiated{' '}
                {data.round_no - 1} of {data.max_reinitiations} times.
              </p>
            </>
          )}
        </div>
      )}
    </form>
  );
}

interface FieldBoxProps {
  field: CaseField;
  value: string;
  onChange: (value: string) => void;
}

function FieldBox({ field, value, onChange }: FieldBoxProps) {
  const id = useId();
  // Decided once, so the box does not change while typing.
  const [long] = useState(field.value.length > 60 || field.value.includes('\n'));
  const shared = {
    id,
    value,
    readOnly: !field.editable,
    maxLength: field.editable ? 4000 : undefined,
    autoComplete: 'off',
  };
  return (
    <div className={`flex min-w-0 flex-col gap-1 ${long ? 'col-span-full' : ''}`}>
      <label htmlFor={id} className="field-label text-[11px]! break-words">
        {field.name}
        {field.masked && ' · masked'}
      </label>
      {long ? (
        <textarea {...shared} rows={3} className="input case-input py-2" onChange={(event) => onChange(event.target.value)} />
      ) : (
        <input
          {...shared}
          className={`input case-input ${field.masked ? 'font-mono' : ''}`}
          onChange={(event) => onChange(event.target.value)}
        />
      )}
    </div>
  );
}

function TechError({ data, onDone }: { data: CaseData; onDone: (message: string) => void }) {
  const { user } = useAuth();
  const [asking, setAsking] = useState(false);
  const problem = data.tech_error!;
  return (
    <div className="flex flex-col gap-3 border-t border-line pt-4">
      <p className="rounded-md bg-danger-soft px-3.5 py-3 text-[13px] text-danger">
        <strong>Tech error:</strong> {problem.reason}
      </p>
      {user.is_admin ? (
        <Button onClick={() => setAsking(true)}>Re-initiate</Button>
      ) : (
        <p className="text-xs text-ink-muted">IT has to solve this. An Admin then re-initiates the case.</p>
      )}
      {asking && (
        <ConfirmDialog
          choice={{ item: { id: data.id, number: data.number, maybe_contacted: problem.maybe_contacted } }}
          onClose={() => setAsking(false)}
          onDone={(message) => {
            setAsking(false);
            onDone(message);
          }}
        />
      )}
    </div>
  );
}
