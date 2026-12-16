import { useEffect, useId, useRef, useState } from 'react';
import type { FormEvent } from 'react';

import { api, errorMessage } from '../api';
import { useAuth } from '../auth';
import { CloseIcon } from '../components/icons';
import { Button, Dialog, ErrorNote, Field } from '../components/ui';
import type { Process, Role, User } from './Users';

interface Props {
  /** null: create a new user */
  user: User | null;
  processes: Process[];
  onClose: () => void;
  onChanged: () => Promise<void>;
}

/** Process ID → may see masked fields in full. */
type Picked = Map<number, boolean>;

const passwordOf = (reply: { temporary_password: string }) => reply.temporary_password;

export function UserDrawer({ user, processes, onClose, onChanged }: Props) {
  const me = useAuth().user;
  const isMe = user?.id === me.id;
  const [name, setName] = useState(user?.name ?? '');
  const [email, setEmail] = useState(user?.email ?? '');
  const [description, setDescription] = useState(user?.description ?? '');
  const [role, setRole] = useState<Role>(user?.role ?? 'USER');
  const [picked, setPicked] = useState<Picked>(
    () => new Map(user?.access.map((access) => [access.process_id, access.can_view_masked])),
  );
  const [password, setPassword] = useState('');
  const [created, setCreated] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const drawer = useRef<HTMLElement>(null);
  const descriptionId = useId();

  const generate = async () => {
    try {
      setPassword(passwordOf(await api('POST', '/users/temporary-password')));
    } catch (problem) {
      setError(errorMessage(problem));
    }
  };
  useEffect(() => {
    // On narrow screens the form appears below the table.
    const element = drawer.current;
    if (element && element.getBoundingClientRect().top > window.innerHeight / 2) {
      element.scrollIntoView({ behavior: 'smooth' });
    }
    if (!user) void generate();
  }, [user === null]);

  const save = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError('');
    const access = [...picked].map(([process_id, can_view_masked]) => ({ process_id, can_view_masked }));
    const body = { name, email, description, role, access: role === 'ADMIN' ? [] : access };
    try {
      if (user) await api('PUT', `/users/${user.id}`, { body });
      else await api('POST', '/users', { body: { ...body, temporary_password: password } });
      await onChanged();
      if (user) onClose();
      else setCreated(true);
    } catch (problem) {
      setError(errorMessage(problem));
    } finally {
      setBusy(false);
    }
  };

  const title = user ? 'Edit user' : 'Create user';
  return (
    <aside ref={drawer} aria-label={title} className="card drawer min-w-0 flex-[2_1_380px] p-6">
      <form className="flex flex-col gap-4" onSubmit={(event) => void save(event)}>
        <div className="flex items-center justify-between">
          <h2 className="section-title">{title}</h2>
          <button type="button" aria-label="Close" className="cursor-pointer p-2 text-ink-muted" onClick={onClose}>
            <CloseIcon />
          </button>
        </div>
        <Field label="Name" star required maxLength={200} value={name} onChange={(event) => setName(event.target.value)} />
        <Field
          label="Email"
          type="email"
          star
          required
          maxLength={254}
          value={email}
          onChange={(event) => setEmail(event.target.value)}
        />
        <div className="flex flex-col gap-1.5">
          <label htmlFor={descriptionId} className="field-label">
            Description
          </label>
          <textarea
            id={descriptionId}
            rows={2}
            maxLength={500}
            className="input resize-y py-2.5"
            value={description}
            onChange={(event) => setDescription(event.target.value)}
          />
        </div>
        <fieldset>
          <legend className="field-label mb-2">Role</legend>
          <div className="flex gap-2">
            {(['ADMIN', 'USER'] as const).map((option) => (
              <button
                key={option}
                type="button"
                aria-pressed={role === option}
                disabled={isMe}
                className="role-button"
                onClick={() => setRole(option)}
              >
                {option === 'ADMIN' ? 'Admin' : 'User'}
              </button>
            ))}
          </div>
          {isMe && <p className="mt-2 text-xs text-ink-muted">Only another Admin can change your role.</p>}
        </fieldset>
        <fieldset>
          <legend className="field-label mb-2">Assign processes</legend>
          {role === 'ADMIN' ? (
            <p className="text-[13px] text-ink-muted">Admins see all processes.</p>
          ) : (
            <ProcessPicker processes={processes} picked={picked} onChange={setPicked} />
          )}
        </fieldset>
        {!user && <PasswordField password={password} onGenerate={generate} />}
        {error && <ErrorNote>{error}</ErrorNote>}
        <div className="flex justify-end gap-3 pt-1">
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" disabled={busy || (!user && !password)}>
            {user ? 'Save changes' : 'Create user'}
          </Button>
        </div>
      </form>
      {user && !isMe && <AccountActions user={user} onChanged={onChanged} />}
      {created && (
        <Dialog title="User created" mustChoose onClose={onClose}>
          <p className="text-ink-muted">
            Give {name} this temporary password in a safe way. It is valid for 7 days and cannot be shown again.
          </p>
          <PasswordField password={password} />
          <Button className="self-end" onClick={onClose}>
            Done
          </Button>
        </Dialog>
      )}
    </aside>
  );
}

interface PickerProps {
  processes: Process[];
  picked: Picked;
  onChange: (picked: Picked) => void;
}

function ProcessPicker({ processes, picked, onChange }: PickerProps) {
  if (processes.length === 0) {
    return <p className="text-[13px] text-ink-muted">There are no processes yet. You can assign them later.</p>;
  }
  const change = (edit: (copy: Picked) => void) => {
    const copy = new Map(picked);
    edit(copy);
    onChange(copy);
  };
  return (
    <>
      <div className="overflow-hidden rounded-md border border-line">
        <div className="field-label flex justify-between bg-surface-sunken px-3.5 py-2 text-[11px]">
          <span>Process</span>
          <span>View masked data</span>
        </div>
        {processes.map(({ id, name }) => {
          const on = picked.has(id);
          const unmasked = picked.get(id) ?? false;
          return (
            <div key={id} className={`picker-row ${on ? 'font-semibold' : 'bg-[#fbfcfd]'}`}>
              <label className="flex flex-1 cursor-pointer items-center gap-2.5 self-stretch">
                <input
                  type="checkbox"
                  className="size-4 accent-brand"
                  checked={on}
                  onChange={() => change((copy) => (on ? copy.delete(id) : copy.set(id, false)))}
                />
                {name}
              </label>
              <button
                type="button"
                role="switch"
                className="switch"
                aria-checked={unmasked}
                aria-label={`View masked data for ${name}`}
                disabled={!on}
                onClick={() => change((copy) => copy.set(id, !unmasked))}
              />
            </div>
          );
        })}
      </div>
      <p className="mt-2 text-xs leading-4 text-ink-muted">
        A process gives access to all of its CPV Masters. Masked fields stay masked for this user unless{' '}
        <strong>View masked data</strong> is on for that process. Admins always see full values.
      </p>
    </>
  );
}

/** With onGenerate: the form field of the design. Without: the final password, with a Copy button. */
function PasswordField({ password, onGenerate }: { password: string; onGenerate?: () => Promise<void> }) {
  const [copied, setCopied] = useState(false);
  const id = useId();
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(password);
      setCopied(true);
    } catch {
      /* Not allowed by the browser: the password can still be selected by hand. */
    }
  };
  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={id} className="field-label">
        Temporary password
      </label>
      <div className="flex gap-2">
        <input id={id} readOnly className="input min-w-0 flex-1 font-mono" value={password} />
        {onGenerate ? (
          <Button variant="secondary" className="px-4 text-[13px]" onClick={() => void onGenerate()}>
            Generate
          </Button>
        ) : (
          <Button variant="secondary" className="px-4 text-[13px]" onClick={() => void copy()}>
            {copied ? 'Copied' : 'Copy'}
          </Button>
        )}
      </div>
      <span className="text-xs leading-4 text-ink-muted">
        {onGenerate && 'Shown once. '}At first sign-in the user must set a new password and link an authenticator app.
      </span>
    </div>
  );
}

const ACTIONS = {
  'reset-password': {
    button: 'Reset password',
    title: 'Reset password?',
    text: 'The old password stops working, and the user is signed out everywhere. You get a temporary password to pass on.',
  },
  'reset-mfa': {
    button: 'Reset MFA',
    title: 'Reset MFA?',
    text: 'The linked device stops working, and the user is signed out everywhere. At the next sign-in they link a new device. Check that the request really comes from this person.',
  },
  disable: {
    button: 'Disable user',
    title: 'Disable this user?',
    text: 'The user is signed out at once and cannot sign in. You can enable them again later.',
  },
  enable: {
    button: 'Enable user',
    title: 'Enable this user?',
    text: 'The user can sign in again with the same password and device.',
  },
};
type Action = keyof typeof ACTIONS;

function AccountActions({ user, onChanged }: { user: User; onChanged: () => Promise<void> }) {
  const [action, setAction] = useState<Action | null>(null);
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const available: Action[] = [
    'reset-password',
    ...(user.mfa_enabled ? (['reset-mfa'] as const) : []),
    user.is_active ? 'disable' : 'enable',
  ];
  const close = () => {
    setAction(null);
    setPassword('');
    setError('');
  };
  const run = async (chosen: Action) => {
    setBusy(true);
    setError('');
    try {
      const reply = await api<{ temporary_password: string } | undefined>('POST', `/users/${user.id}/${chosen}`);
      if (reply) setPassword(passwordOf(reply));
      else close();
      await onChanged();
    } catch (problem) {
      setError(errorMessage(problem));
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="mt-6 border-t border-line pt-4" aria-label="Account">
      <h3 className="field-label mb-2">Account</h3>
      <div className="flex flex-wrap gap-2">
        {available.map((option) => (
          <Button
            key={option}
            variant="secondary"
            className={`px-4 text-[13px] ${option === 'disable' ? 'text-danger' : ''}`}
            onClick={() => setAction(option)}
          >
            {ACTIONS[option].button}
          </Button>
        ))}
      </div>
      {action && password && (
        <Dialog title="Password reset" mustChoose onClose={close}>
          <p className="text-ink-muted">
            Give {user.name} this temporary password in a safe way. It is valid for 7 days and cannot be shown again.
          </p>
          <PasswordField password={password} />
          <Button className="self-end" onClick={close}>
            Done
          </Button>
        </Dialog>
      )}
      {action && !password && (
        <Dialog title={ACTIONS[action].title} onClose={close}>
          <p>
            <strong>{user.name}</strong> ({user.email})
          </p>
          <p className="text-ink-muted">{ACTIONS[action].text}</p>
          {error && <ErrorNote>{error}</ErrorNote>}
          <div className="flex justify-end gap-3">
            <Button variant="secondary" onClick={close}>
              Cancel
            </Button>
            <Button
              variant={action === 'disable' ? 'danger' : 'primary'}
              disabled={busy}
              onClick={() => void run(action)}
            >
              {ACTIONS[action].button}
            </Button>
          </div>
        </Dialog>
      )}
    </section>
  );
}
