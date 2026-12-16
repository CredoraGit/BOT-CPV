import { useEffect, useState } from 'react';

import { api, errorMessage } from './api';

/** Loads data once, when the page opens. */
export function useLoad<T>(path: string) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    let current = true;
    api<T>('GET', path).then(
      (reply) => current && setData(reply),
      (problem: unknown) => current && setError(errorMessage(problem)),
    );
    return () => {
      current = false;
    };
  }, [path]);
  return { data, error };
}
