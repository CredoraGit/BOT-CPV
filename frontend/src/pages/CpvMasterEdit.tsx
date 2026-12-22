import { useState } from 'react';
import type { FormEvent } from 'react';
import { useNavigate, useParams, useSearchParams } from 'react-router';

import { api, errorMessage } from '../api';
import { Breadcrumb, Button, ButtonLink, ErrorNote, Field, TextArea } from '../components/ui';
import { useLoad } from '../useLoad';
import type { BotSettings, Master, MasterField, MastersPage } from './CpvMasters';
import { FieldBuilder } from './FieldBuilder';

const NO_BOT: BotSettings = {
  bot_campaign_id: null,
  bot_file_name: null,
  bot_card_name_field: null,
  bot_sales_agent_field: null,
  bot_agent_code_field: null,
};

export function CpvMasterEdit() {
  const { id } = useParams();
  const { data, error } = useLoad<MastersPage>('/cpv-masters');
  if (error) return <ErrorNote>{error}</ErrorNote>;
  if (!data) return null;
  const master = data.masters.find((item) => String(item.id) === id) ?? null;
  if (id !== undefined && !master) return <ErrorNote>This CPV Master does not exist.</ErrorNote>;
  return <MasterForm master={master} processes={data.processes} />;
}

function MasterForm({ master, processes }: { master: Master | null; processes: MastersPage['processes'] }) {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [name, setName] = useState(master?.name ?? '');
  const [description, setDescription] = useState(master?.description ?? '');
  const [processId, setProcessId] = useState(String(master?.process_id ?? params.get('process') ?? ''));
  const [fields, setFields] = useState<MasterField[]>(master?.fields ?? []);
  const [bot, setBot] = useState<BotSettings>(() => {
    if (!master) return NO_BOT;
    const { bot_campaign_id, bot_file_name, bot_card_name_field, bot_sales_agent_field, bot_agent_code_field } = master;
    return { bot_campaign_id, bot_file_name, bot_card_name_field, bot_sales_agent_field, bot_agent_code_field };
  });
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const processName = processes.find((process) => String(process.id) === processId)?.name ?? '';

  const save = async (event: FormEvent) => {
    event.preventDefault();
    if (draft.trim()) {
      setError(`"${draft.trim()}" is not added yet. Click Add field, or clear the box.`);
      return;
    }
    setBusy(true);
    setError('');
    const body = { process_id: Number(processId), name, description, fields, ...usable(bot, fields) };
    try {
      await (master ? api('PUT', `/cpv-masters/${master.id}`, { body }) : api('POST', '/cpv-masters', { body }));
      await navigate('/cpv-masters');
    } catch (problem) {
      setError(errorMessage(problem));
      setBusy(false);
    }
  };

  const title = master ? 'Edit CPV Master' : 'Create CPV Master';
  return (
    <form className="page edit-page" onSubmit={(event) => void save(event)}>
      <title>{`${title} — Credora CPV`}</title>
      <header>
        <Breadcrumb to="/cpv-masters" parent="CPV Master" current={master?.name ?? 'Create'} />
        <h1 className="page-title tracking-[1px]">{title}</h1>
      </header>

      <div className="flex flex-wrap items-start gap-6">
        <div className="flex min-w-0 flex-[3_1_560px] flex-col gap-6 max-[620px]:basis-full">
          <section className="card rise flex flex-col gap-4.5 p-6">
            <h2 className="section-title">Details</h2>
            <Field
              label="Name"
              star
              required
              maxLength={100}
              hint={
                master && name !== master.name
                  ? 'Power Automate sends this name. Change it in the flow as well, or new cases will be refused.'
                  : undefined
              }
              value={name}
              onChange={(event) => setName(event.target.value)}
            />
            <TextArea
              label="Description"
              rows={2}
              maxLength={500}
              value={description}
              onChange={(event) => setDescription(event.target.value)}
            />
            <div className="flex flex-col gap-1.5">
              <label htmlFor="process" className="field-label">
                Process <span className="text-danger">*</span>
              </label>
              <select
                id="process"
                required
                // Its cases and user rights belong to the process, so it stays where it is.
                disabled={master !== null}
                className="input"
                value={processId}
                onChange={(event) => setProcessId(event.target.value)}
              >
                <option value="">Choose a process</option>
                {processes.map((process) => (
                  <option key={process.id} value={process.id}>
                    {process.name}
                    {process.master_count > 0 &&
                      ` (${process.master_count} ${process.master_count === 1 ? 'master' : 'masters'})`}
                  </option>
                ))}
              </select>
              <span className="text-xs text-ink-muted">
                {processes.length === 0
                  ? 'Create a process first, on the Process page.'
                  : 'A process can have several CPV Masters, one per product, such as ENBD Cards, ENBD Personal Loans and ENBD Auto Loans.'}
              </span>
            </div>
          </section>
          <FieldBuilder fields={fields} draft={draft} onChange={setFields} onDraft={setDraft} />
          <BotCard value={usable(bot, fields)} fields={fields} onChange={setBot} />
        </div>
        <PowerAutomateCard process={processName} master={name.trim()} fields={fields} />
      </div>

      <footer className="edit-footer">
        {/* Here, so it is visible wherever the page is scrolled to. */}
        <div className="mr-auto min-w-0">{error && <ErrorNote>{error}</ErrorNote>}</div>
        <ButtonLink to="/cpv-masters" variant="secondary">
          Cancel
        </ButtonLink>
        <Button type="submit" disabled={busy}>
          Save CPV Master
        </Button>
      </footer>
    </form>
  );
}

const CHOICES = [
  ['bot_card_name_field', 'Card name', 'card_name'],
  ['bot_sales_agent_field', 'Sales agent name', 'sales_agent_name'],
  ['bot_agent_code_field', 'Agent code', 'agent_code'],
] as const;

/** A field that was removed can no longer be used for the call. */
function usable(bot: BotSettings, fields: MasterField[]): BotSettings {
  const result = { ...bot };
  for (const [key] of CHOICES) {
    if (!fields.some((field) => field.name === result[key])) result[key] = null;
  }
  return result;
}

interface BotProps {
  value: BotSettings;
  fields: MasterField[];
  onChange: (value: BotSettings) => void;
}

function BotCard({ value, fields, onChange }: BotProps) {
  return (
    <section className="card rise flex flex-col gap-4.5 p-6">
      <div>
        <h2 className="section-title">Bot call</h2>
        <p className="mt-1 text-[13px] leading-[18px] text-ink-muted">
          Values from your calling system. Without the campaign ID and file name, no calls are placed for this CPV
          Master.
        </p>
      </div>
      <div className="grid gap-4 min-[761px]:grid-cols-2">
        <Field
          label="Bot campaign ID"
          type="number"
          min={1}
          max={2147483647}
          hint="campaign_id in the calling system"
          value={value.bot_campaign_id ?? ''}
          onChange={(event) =>
            onChange({ ...value, bot_campaign_id: event.target.value ? Number(event.target.value) : null })
          }
        />
        <Field
          label="Bot file name"
          maxLength={255}
          spellCheck={false}
          hint="file_name, sent exactly as typed"
          value={value.bot_file_name ?? ''}
          onChange={(event) => onChange({ ...value, bot_file_name: event.target.value || null })}
        />
      </div>
      <div className="grid gap-4 min-[761px]:grid-cols-3">
        {CHOICES.map(([key, label, sentAs]) => (
          <div key={key} className="flex flex-col gap-1.5">
            <label htmlFor={key} className="field-label">
              {label}
            </label>
            <select
              id={key}
              className="input"
              value={value[key] ?? ''}
              onChange={(event) => onChange({ ...value, [key]: event.target.value || null })}
            >
              <option value="">Leave empty</option>
              {fields.map((field) => (
                <option key={field.name}>{field.name}</option>
              ))}
            </select>
            <span className="text-xs text-ink-muted">Field sent as {sentAs}</span>
          </div>
        ))}
      </div>
      <p className="text-xs leading-4 text-ink-muted">
        The customer&apos;s name and number come from the fields with the types Customer name and Mobile.
      </p>
    </section>
  );
}

interface CardProps {
  process: string;
  master: string;
  fields: MasterField[];
}

function PowerAutomateCard({ process, master, fields }: CardProps) {
  const [copied, setCopied] = useState('');
  // Built as text: an object would move field names that are numbers to the front.
  const lines = [
    ['process', process],
    ['cpv_master', master],
    ['submission_id', '…'],
    ...fields.map((field) => [field.name, field.type === 'BOOKING_DATE' ? 'YYYY-MM-DD' : '…']),
  ].map(([key, value]) => `  ${JSON.stringify(key)}: ${JSON.stringify(value)}`);
  const json = `{\n${lines.join(',\n')}\n}`;
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(json);
      setCopied(json);
    } catch {
      /* Not allowed by the browser: the text can still be selected by hand. */
    }
  };
  return (
    <aside className="card rise flex min-w-0 flex-[2_1_320px] flex-col gap-3 p-5">
      <h2 className="section-title">Power Automate body</h2>
      <p className="text-[13px] leading-[18px] text-ink-muted">
        Updates as you add fields. Copy it into the flow&apos;s HTTP action, then replace each … with the answer from
        your form. For <strong>submission_id</strong>, use the form&apos;s Response Id.
      </p>
      <div className="endpoint">POST /api/v1/cases</div>
      <pre className="code-block p-3" aria-label="JSON for Power Automate">
        {json}
      </pre>
      <Button variant="secondary" className="button-small self-start" onClick={() => void copy()}>
        {copied === json ? 'Copied' : 'Copy JSON'}
      </Button>
    </aside>
  );
}
