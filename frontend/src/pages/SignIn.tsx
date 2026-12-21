import { useEffect, useState } from 'react';
import type { FormEvent, ReactNode } from 'react';

import { api, errorMessage } from '../api';
import logo from '../assets/credora-logo-white.svg';
import type { AuthState, Step } from '../auth';
import { CodeInput } from '../components/CodeInput';
import { LockIcon, InfoIcon } from '../components/icons';
import { QrCode } from '../components/QrCode';
import { Button, ErrorNote, Field } from '../components/ui';
import { SignInScene } from './SignInScene';

interface StepProps {
  send: (path: string, body: unknown) => Promise<void>;
  busy: boolean;
  error: string;
}

interface Props {
  step: Step;
  onState: (state: AuthState) => void;
  onRefresh: () => Promise<void>;
}

const FORMS = { LOGIN: Login, MFA: Verify, NEW_PASSWORD: NewPassword, MFA_SETUP: MfaSetup };

export function SignIn({ step, onState, onRefresh }: Props) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const send = async (path: string, body: unknown) => {
    setBusy(true);
    setError('');
    try {
      onState(await api<AuthState>('POST', `/auth/${path}`, { body }));
    } catch (problem) {
      setError(errorMessage(problem));
      // The server may have ended this attempt, e.g. because the account is now locked.
      await onRefresh();
    } finally {
      setBusy(false);
    }
  };

  if (step === 'DONE') return null;
  const Form = FORMS[step];
  return (
    <div className="relative min-h-dvh overflow-hidden bg-brand">
      <title>Sign in — Credora CPV</title>
      <SignInScene />
      {/* Sizes follow the window (sign-in.css), so everything fits without scrolling down to it. */}
      <div className="sign-in-page relative z-1">
        <img src={logo} alt="Credora Financing Brokers L.L.C." className="sign-in-logo block h-auto" />
        <main className={`flex flex-1 items-center ${step === 'LOGIN' ? 'justify-start' : 'justify-center'}`}>
          <div className="sign-in-card w-full max-w-[420px] rounded-lg bg-surface-card shadow-[0_12px_40px_rgba(45,27,78,0.28)]">
            {/* The key starts every step with empty fields. */}
            <div key={step} className="sign-in-step">
              <Form send={send} busy={busy} error={error} />
              {step !== 'LOGIN' && (
                <button
                  type="button"
                  className="cursor-pointer self-center p-1 text-brand hover:text-brand-hover"
                  onClick={() => void send('logout', undefined)}
                >
                  Back to sign in
                </button>
              )}
              {step === 'MFA' && (
                <p className="text-center text-xs text-ink-muted">
                  Lost your device? Ask IT to reset your MFA. Every reset is logged.
                </p>
              )}
            </div>
          </div>
        </main>
        <div className="sign-in-bottom">
          {/* Written like the word "Credora" in the logo: geometric, mixed case, set tight. */}
          <div className="sign-in-tagline font-display font-semibold tracking-[-0.5px] text-white">
            Automated CPV Platform
          </div>
          <footer className="text-xs text-on-sidebar-muted">
            © {new Date().getFullYear()} Credora Financing Brokers L.L.C. All rights reserved.
          </footer>
        </div>
      </div>
    </div>
  );
}

function Heading({ title, children, icon = false }: { title: string; children: ReactNode; icon?: boolean }) {
  return (
    <>
      {icon && (
        <div className="flex size-13 items-center justify-center self-center rounded-pill bg-brand-soft text-brand">
          <LockIcon />
        </div>
      )}
      <div className={icon ? 'text-center' : ''}>
        <h1 className="page-title mb-1.5 tracking-[1px]">{title}</h1>
        <p className="text-ink-muted">{children}</p>
      </div>
    </>
  );
}

const onSubmit = (action: () => void) => (event: FormEvent) => {
  event.preventDefault();
  action();
};

function Login({ send, busy, error }: StepProps) {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  return (
    <form className="contents" onSubmit={onSubmit(() => void send('login', { email, password }))}>
      <Heading title="Sign in">Use the email and password your IT admin gave you.</Heading>
      <Field
        label="Email"
        type="email"
        autoComplete="username"
        autoFocus
        required
        maxLength={254}
        value={email}
        onChange={(event) => setEmail(event.target.value)}
      />
      <Field
        label="Password"
        type="password"
        autoComplete="current-password"
        required
        maxLength={128}
        value={password}
        onChange={(event) => setPassword(event.target.value)}
      />
      {error && <ErrorNote>{error}</ErrorNote>}
      <Button type="submit" disabled={busy}>
        Continue
      </Button>
      <div className="flex items-start gap-2.5 rounded-md bg-info-soft px-3.5 py-3 text-xs leading-4 text-info">
        <InfoIcon />
        <span>
          First sign-in with a temporary password? You&apos;ll set a new password and link an authenticator app next.
        </span>
      </div>
    </form>
  );
}

function CodeForm({ send, busy, error, path, button }: StepProps & { path: string; button: string }) {
  const [code, setCode] = useState('');
  const submit = async () => {
    await send(path, { code });
    setCode('');
  };
  return (
    <form className="flex flex-col gap-5" onSubmit={onSubmit(() => void submit())}>
      <CodeInput value={code} onChange={setCode} />
      {error && <ErrorNote>{error}</ErrorNote>}
      <Button type="submit" disabled={busy || code.length < 6}>
        {button}
      </Button>
    </form>
  );
}

function Verify(props: StepProps) {
  return (
    <>
      <Heading title="Verify it's you" icon>
        Enter the 6-digit code from your authenticator app.
      </Heading>
      <CodeForm {...props} path="mfa" button="Verify and sign in" />
    </>
  );
}

function NewPassword({ send, busy, error }: StepProps) {
  const [password, setPassword] = useState('');
  const [repeated, setRepeated] = useState('');
  const [different, setDifferent] = useState(false);
  const submit = () => {
    setDifferent(password !== repeated);
    if (password === repeated) void send('new-password', { password });
  };
  const message = different ? 'The two passwords are not the same.' : error;
  return (
    <form className="contents" onSubmit={onSubmit(submit)}>
      <Heading title="Set a new password" icon>
        Your temporary password works only once. Choose your own password to continue.
      </Heading>
      <Field
        label="New password"
        type="password"
        autoComplete="new-password"
        hint="At least 12 characters. A few random words work well."
        autoFocus
        required
        minLength={12}
        maxLength={128}
        value={password}
        onChange={(event) => setPassword(event.target.value)}
      />
      <Field
        label="Repeat new password"
        type="password"
        autoComplete="new-password"
        required
        maxLength={128}
        value={repeated}
        onChange={(event) => setRepeated(event.target.value)}
      />
      {message && <ErrorNote>{message}</ErrorNote>}
      <Button type="submit" disabled={busy}>
        Save and continue
      </Button>
    </form>
  );
}

function MfaSetup(props: StepProps) {
  const [setup, setSetup] = useState<{ secret: string; uri: string } | null>(null);
  const [problem, setProblem] = useState('');
  useEffect(() => {
    api<{ secret: string; uri: string }>('POST', '/auth/mfa-setup').then(setSetup, (reason) =>
      setProblem(errorMessage(reason)),
    );
  }, []);
  return (
    <>
      <Heading title="Link your phone" icon>
        Scan this code with an authenticator app, such as Microsoft Authenticator. Then enter the 6-digit code it shows.
      </Heading>
      {problem && <ErrorNote>{problem}</ErrorNote>}
      {setup && (
        <>
          <div className="self-center rounded-md border border-line p-1">
            <QrCode text={setup.uri} label="QR code for your authenticator app" />
          </div>
          <div className="text-center text-xs text-ink-muted">
            Can&apos;t scan it? Enter this key in the app:
            <div className="mt-1 font-mono text-[13px] break-words text-ink">
              {setup.secret.match(/.{1,4}/g)?.join(' ')}
            </div>
          </div>
          <CodeForm {...props} path="mfa-setup/confirm" button="Finish and sign in" />
        </>
      )}
    </>
  );
}
