import { useState } from 'react';
import type { FormEvent } from 'react';

import { api, errorMessage } from '../api';
import { Button, Dialog, ErrorNote, Field, TextArea } from '../components/ui';
import type { EmailApi } from './Processes';

const EXAMPLE = `POST https://…
Authorization: Bearer {{secret:EIB_EMAIL_KEY}}
Content-Type: application/json

{ "email": "{{Customer Email}}" }`;

interface Props {
  processId: number | null;
  value: EmailApi | null;
  hosts: string[];
  secrets: string[];
  onClose: () => void;
  onSave: (value: EmailApi) => void;
}

/** The request is checked here, but stored only when the process is saved. */
export function EmailApiDialog({ processId, value, hosts, secrets, onClose, onSave }: Props) {
  const [name, setName] = useState(value?.name ?? 'Email CPV — send verification');
  const [description, setDescription] = useState(value?.description ?? '');
  const [raw, setRaw] = useState(value?.raw_request ?? '');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const save = async (event: FormEvent) => {
    event.preventDefault();
    // React also passes events to the page behind this window, which is a form too.
    event.stopPropagation();
    setBusy(true);
    setError('');
    try {
      if (raw !== value?.raw_request) {
        await api('POST', '/processes/check-email-api', { body: { process_id: processId, raw_request: raw } });
      }
      onSave({
        name,
        description,
        raw_request: raw,
        last_test_at: value?.last_test_at ?? null,
        last_test_ok: value?.last_test_ok ?? null,
      });
    } catch (problem) {
      setError(errorMessage(problem));
      setBusy(false);
    }
  };

  return (
    <Dialog title={value ? 'Edit API' : 'Create API'} wide onClose={onClose}>
      <form className="flex flex-col gap-4" onSubmit={(event) => void save(event)}>
        <Field
          label="Name"
          star
          required
          maxLength={100}
          value={name}
          onChange={(event) => setName(event.target.value)}
        />
        <Field
          label="Description"
          maxLength={500}
          value={description}
          onChange={(event) => setDescription(event.target.value)}
        />
        <TextArea
          label="API (raw request)"
          star
          required
          rows={9}
          maxLength={20000}
          spellCheck={false}
          placeholder={EXAMPLE}
          className="bg-surface-sunken font-mono text-xs leading-[18px]"
          hint="Paste the full request: method, URL, headers, an empty line and the body."
          value={raw}
          onChange={(event) => setRaw(event.target.value)}
        />
        <div className="rounded-md bg-info-soft px-3.5 py-3 text-xs leading-[18px] text-info">
          <p>
            <strong>Never paste a real key here.</strong> IT stores keys in the server&apos;s .env file, and you write{' '}
            {'{{secret:NAME}}'} in their place, also in the address (for Power Automate, after sig=).
          </p>
          <p>
            Available keys: <strong>{secrets.join(', ') || 'none yet'}</strong>
          </p>
          <p>
            Approved servers: <strong>{hosts.join(', ') || 'none yet'}</strong>
          </p>
          <p>Also available: {'{{case_id}}'} and {'{{attempt_id}}'}.</p>
        </div>
        {error && <ErrorNote>{error}</ErrorNote>}
        <div className="flex justify-end gap-3">
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" disabled={busy}>
            Save API
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
