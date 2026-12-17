import { useEffect, useState } from 'react';

import { api, errorMessage } from './api';

interface Options {
  /** Sent with POST, for searches that must not end up in an address. */
  body?: unknown;
  /** Loads again by itself after this many milliseconds. Does not keep the session alive. */
  every?: number;
}

/** Loads data when the page opens, when the request changes, and again after `reload()`. */
export function useLoad<T>(path: string, { body, every }: Options = {}) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState('');
  const [round, setRound] = useState(0);
  const sent = body === undefined ? undefined : JSON.stringify(body);
  useEffect(() => {
    let current = true;
    const load = async (background: boolean) => {
      const parsed = sent === undefined ? undefined : (JSON.parse(sent) as unknown);
      try {
        const reply = await api<T>(sent === undefined ? 'GET' : 'POST', path, { background, body: parsed });
        if (!current) return;
        setData(reply);
        setError('');
      } catch (problem) {
        // A failed refresh keeps what is on screen; the next one may work again.
        if (current && !background) setError(errorMessage(problem));
      }
    };
    void load(false);
    const timer = every ? setInterval(() => void load(true), every) : undefined;
    return () => {
      current = false;
      clearInterval(timer);
    };
  }, [path, sent, every, round]);
  return { data, error, reload: () => setRound((value) => value + 1) };
}
