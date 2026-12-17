import { useState } from 'react';
import type { FormEvent } from 'react';
import { useNavigate, useParams } from 'react-router';

import { api, errorMessage } from '../api';
import { PlusIcon } from '../components/icons';
import { Badge, Breadcrumb, Button, ButtonLink, ErrorNote, Field, TextArea } from '../components/ui';
import { useLoad } from '../useLoad';
import { EmailApiDialog } from './EmailApiDialog';
import { DAYS } from './Processes';
import type { EmailApi, Process, ProcessesPage } from './Processes';

export function ProcessEdit() {
  const { id } = useParams();
  const { data, error } = useLoad<ProcessesPage>('/processes');
  if (error) return <ErrorNote>{error}</ErrorNote>;
  if (!data) return null;
  const process = data.processes.find((item) => String(item.id) === id) ?? null;
  if (id !== undefined && !process) return <ErrorNote>This process does not exist.</ErrorNote>;
  return <ProcessForm process={process} hosts={data.approved_hosts} secrets={data.secret_names} />;
}

interface FormProps {
  process: Process | null;
  hosts: string[];
  secrets: string[];
}

function ProcessForm({ process, hosts, secrets }: FormProps) {
  const navigate = useNavigate();
  const [name, setName] = useState(process?.name ?? '');
  const [description, setDescription] = useState(process?.description ?? '');
  const [dnc, setDnc] = useState(process?.dnc_enabled ?? true);
  const [retries, setRetries] = useState(String(process?.retry_count ?? 2));
  const [gap, setGap] = useState(String(process?.retry_gap_minutes ?? 60));
  const [days, setDays] = useState(process?.calling_days ?? [1, 2, 3, 4, 5, 6]);
  const [from, setFrom] = useState(process?.calling_from ?? '09:00');
  const [to, setTo] = useState(process?.calling_to ?? '18:00');
  const [botProcessId, setBotProcessId] = useState(String(process?.bot_process_id ?? ''));
  const [emailApi, setEmailApi] = useState(process?.email_api ?? null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const save = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError('');
    const body = {
      name,
      description,
      dnc_enabled: dnc,
      retry_count: Number(retries),
      retry_gap_minutes: Number(gap),
      calling_days: days,
      calling_from: from,
      calling_to: to,
      bot_process_id: botProcessId ? Number(botProcessId) : null,
      email_api: emailApi && {
        name: emailApi.name,
        description: emailApi.description,
        raw_request: emailApi.raw_request,
      },
    };
    try {
      await (process ? api('PUT', `/processes/${process.id}`, { body }) : api('POST', '/processes', { body }));
      await navigate('/processes');
    } catch (problem) {
      setError(errorMessage(problem));
      setBusy(false);
    }
  };

  const toggleDay = (day: number) =>
    setDays(days.includes(day) ? days.filter((item) => item !== day) : [...days, day].sort((a, b) => a - b));

  const title = process ? 'Edit process' : 'Create new process';
  return (
    <form className="page edit-page" onSubmit={(event) => void save(event)}>
      <title>{`${title} — Credora CPV`}</title>
      <header>
        <Breadcrumb to="/processes" parent="Processes" current={process?.name ?? title} />
        <h1 className="page-title tracking-[1px]">{title}</h1>
      </header>

      <div className="flex w-full max-w-[880px] flex-col gap-6">
        <section className="card rise flex flex-col gap-4.5 p-6">
          <h2 className="section-title">Process details</h2>
          <Field
            label="Name"
            star
            required
            maxLength={100}
            hint={
              process && name !== process.name
                ? 'Power Automate sends this name. Change it in the flow as well, or new cases will be refused.'
                : undefined
            }
            value={name}
            onChange={(event) => setName(event.target.value)}
          />
          <TextArea
            label="Description"
            rows={3}
            maxLength={500}
            value={description}
            onChange={(event) => setDescription(event.target.value)}
          />
        </section>

        <section className="card rise flex flex-col gap-5 p-6">
          <h2 className="section-title">Configuration</h2>
          <label
            className={`flex cursor-pointer items-start gap-3 rounded-md px-4 py-3.5 transition-colors ${dnc ? 'bg-brand-soft' : 'bg-surface-sunken'}`}
          >
            <input
              type="checkbox"
              className="mt-px size-4.5 flex-none accent-brand"
              checked={dnc}
              onChange={() => setDnc(!dnc)}
            />
            <span>
              <span className="block font-semibold">Check DNC</span>
              <span className="mt-0.5 block text-[13px] leading-[18px] text-ink-muted">
                Check the DNC API before every call. Customers on DNC are sent to Email CPV instead of the bot.
              </span>
            </span>
          </label>
          <div className="grid gap-4 min-[761px]:grid-cols-2">
            <Field
              label="Retry count"
              type="number"
              required
              min={0}
              max={2}
              hint={'Bot retries after "call not successful", at most 2. Then the case goes to Email CPV.'}
              value={retries}
              onChange={(event) => setRetries(event.target.value)}
            />
            <Field
              label="Retry gap (minutes)"
              type="number"
              required
              min={5}
              max={1440}
              hint="Waiting time between attempts, inside calling hours."
              value={gap}
              onChange={(event) => setGap(event.target.value)}
            />
          </div>
          <Field
            label="Bot process ID"
            type="number"
            min={1}
            max={2147483647}
            hint="process_id of this bank in the calling system. Without it, no calls are placed."
            value={botProcessId}
            onChange={(event) => setBotProcessId(event.target.value)}
          />
          <fieldset className="flex flex-col gap-2.5">
            <legend className="field-label mb-2.5">Calling hours (Gulf Standard Time)</legend>
            <div className="flex flex-wrap gap-2">
              {DAYS.map((label, index) => (
                <button
                  key={label}
                  type="button"
                  className="role-button day-button"
                  aria-pressed={days.includes(index + 1)}
                  onClick={() => toggleDay(index + 1)}
                >
                  {label}
                </button>
              ))}
            </div>
            <div className="flex flex-wrap items-center gap-3">
              <label className="flex items-center gap-3 text-ink-muted">
                From
                <input
                  type="time"
                  required
                  className="time-input"
                  value={from}
                  onChange={(event) => setFrom(event.target.value)}
                />
              </label>
              <label className="flex items-center gap-3 text-ink-muted">
                to
                <input
                  type="time"
                  required
                  className="time-input"
                  value={to}
                  onChange={(event) => setTo(event.target.value)}
                />
              </label>
              <span className="text-xs text-ink-muted">
                {days.length
                  ? 'Cases outside these hours wait in the queue.'
                  : 'No days selected: no calls are placed for this process.'}
              </span>
            </div>
          </fieldset>
        </section>

        <EmailSection
          process={process}
          value={emailApi}
          hosts={hosts}
          secrets={secrets}
          onChange={setEmailApi}
        />
      </div>

      <footer className="edit-footer">
        {/* Here, so it is visible wherever the page is scrolled to. */}
        <div className="mr-auto min-w-0">{error && <ErrorNote>{error}</ErrorNote>}</div>
        <ButtonLink to="/processes" variant="secondary">
          Cancel
        </ButtonLink>
        <Button type="submit" disabled={busy}>
          Save process
        </Button>
      </footer>
    </form>
  );
}

interface EmailProps {
  process: Process | null;
  value: EmailApi | null;
  hosts: string[];
  secrets: string[];
  onChange: (value: EmailApi) => void;
}

function EmailSection({ process, value, hosts, secrets, onChange }: EmailProps) {
  const [open, setOpen] = useState(false);
  const [testing, setTesting] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; message: string } | null>(null);
  // Only the saved request can be tested, so a test always shows what will really be used.
  const saved = value !== null && value.raw_request === process?.email_api?.raw_request;
  const passed = result ? result.ok : value?.last_test_ok;

  const test = async () => {
    setTesting(true);
    setResult(null);
    try {
      setResult(await api('POST', `/processes/${process!.id}/test-email-api`));
    } catch (problem) {
      setResult({ ok: false, message: errorMessage(problem) });
    } finally {
      setTesting(false);
    }
  };

  return (
    <section className="card rise flex flex-col gap-4 p-6">
      <div>
        <h2 className="section-title">Email configuration</h2>
        <p className="mt-1 text-[13px] leading-[18px] text-ink-muted">
          The Email CPV API is called when DNC is true or all bot retries fail. DNC and bot APIs are handled in the
          backend.
        </p>
      </div>
      <div className="border-b border-line">
        <span className="inline-block border-b-2 border-brand px-4 py-2.5 font-display font-semibold text-brand">
          API
        </span>
      </div>
      {!value && (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <span className="text-[13px] text-ink-muted">0 APIs</span>
          <Button onClick={() => setOpen(true)}>
            <PlusIcon />
            Create
          </Button>
        </div>
      )}
      {value && (
        <div className="overflow-hidden rounded-md border border-line">
          <div className="flex flex-wrap items-start justify-between gap-3 px-4 py-3.5">
            <div>
              <div className="font-semibold">{value.name}</div>
              <div className="mt-0.5 text-[13px] text-ink-muted">{value.description}</div>
            </div>
            <div className="flex flex-none items-center gap-2">
              {saved && passed === true && <Badge tone="success">Test passed</Badge>}
              {saved && passed === false && <Badge tone="danger">Test failed</Badge>}
              {(!saved || passed == null) && <Badge tone="warning">Not tested</Badge>}
              <Button variant="secondary" className="button-small" disabled={!saved || testing} onClick={() => void test()}>
                {testing ? 'Testing…' : 'Test'}
              </Button>
              <Button variant="secondary" className="button-small" onClick={() => setOpen(true)}>
                Edit
              </Button>
            </div>
          </div>
          {result && (
            <p
              role="status"
              className={`border-t border-line px-4 py-3 text-xs break-words ${result.ok ? 'bg-success-soft text-success' : 'bg-danger-soft text-danger'}`}
            >
              {result.message}
            </p>
          )}
          <pre className="code-block rounded-none border-t border-line px-4 py-3.5 break-all">{value.raw_request}</pre>
        </div>
      )}
      <p className="text-xs leading-4 text-ink-muted">
        {value && !saved
          ? 'Save the process first, then you can test the API. '
          : value && 'Test really sends the request, with sample values and your own email address. '}
        Use CPV Master field names as placeholders, for example {'{{Customer Email}}'}.
      </p>
      {open && (
        <EmailApiDialog
          processId={process?.id ?? null}
          value={value}
          hosts={hosts}
          secrets={secrets}
          onClose={() => setOpen(false)}
          onSave={(next) => {
            onChange(next);
            setResult(null);
            setOpen(false);
          }}
        />
      )}
    </section>
  );
}
