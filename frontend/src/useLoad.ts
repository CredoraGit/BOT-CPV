import { useEffect, useState } from 'react';

import { api, errorMessage } from './api';

/** Loads data when the page opens, and again after `reload()`. */
export function useLoad<T>(path: string) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState('');
  const [round, setRound] = useState(0);
  useEffect(() => {
    let current = true;
    api<T>('GET', path).then(
      (reply) => current && setData(reply),
      (problem: unknown) => current && setError(errorMessage(problem)),
    );
    return () => {
      current = false;
    };
  }, [path, round]);
  return { data, error, reload: () => setRound((value) => value + 1) };
}
