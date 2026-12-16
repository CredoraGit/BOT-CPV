import { createContext, use, useCallback, useEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';

import { api, errorMessage } from './api';
import { Button, ErrorNote } from './components/ui';
import { SignIn } from './pages/SignIn';

export type Step = 'LOGIN' | 'MFA' | 'NEW_PASSWORD' | 'MFA_SETUP' | 'DONE';

export interface Me {
  id: number;
  name: string;
  is_admin: boolean;
  process_count: number;
}

export interface AuthState {
  next_step: Step;
  user: Me | null;
}

interface Auth {
  user: Me;
  signOut: () => Promise<void>;
}

const AuthContext = createContext<Auth | null>(null);
const CHECK_EVERY = 60_000;

export function useAuth(): Auth {
  const auth = use(AuthContext);
  if (!auth) throw new Error('useAuth must be used inside AuthGate');
  return auth;
}

/** Shows the sign-in screens until the server says that signing in is complete. */
export function AuthGate({ children }: { children: ReactNode }) {
  const [state, setState] = useState<AuthState | null>(null);
  const [error, setError] = useState('');
  const usedRecently = useRef(false);
  const signedIn = state?.next_step === 'DONE';

  const refresh = useCallback(async (background = false) => {
    try {
      setState(await api<AuthState>('GET', '/auth/state', { background }));
      setError('');
    } catch (problem) {
      setError(errorMessage(problem));
    }
  }, []);

  useEffect(() => {
    void refresh();
    const recheck = () => void refresh(true);
    window.addEventListener('cpv:signed-out', recheck);
    return () => window.removeEventListener('cpv:signed-out', recheck);
  }, [refresh]);

  // Typing in a long form counts as activity. An unattended screen is hidden when the session ends.
  useEffect(() => {
    if (!signedIn) return;
    const used = () => {
      usedRecently.current = true;
    };
    window.addEventListener('pointerdown', used);
    window.addEventListener('keydown', used);
    const timer = setInterval(() => {
      void refresh(!usedRecently.current);
      usedRecently.current = false;
    }, CHECK_EVERY);
    return () => {
      window.removeEventListener('pointerdown', used);
      window.removeEventListener('keydown', used);
      clearInterval(timer);
    };
  }, [signedIn, refresh]);

  if (!state) {
    if (!error) return null;
    return (
      <main className="mx-auto mt-24 flex max-w-[420px] flex-col gap-4 p-4">
        <ErrorNote>{error}</ErrorNote>
        <Button onClick={() => void refresh()}>Try again</Button>
      </main>
    );
  }
  if (!state.user || !signedIn) {
    return <SignIn step={state.next_step} onState={setState} onRefresh={refresh} />;
  }
  const signOut = async () => setState(await api<AuthState>('POST', '/auth/logout'));
  return <AuthContext value={{ user: state.user, signOut }}>{children}</AuthContext>;
}
