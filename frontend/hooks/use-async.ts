"use client";

import { useCallback, useEffect, useState } from "react";

/**
 * Runs `load` whenever it changes (wrap it in useCallback). The previous data
 * stays on screen while new data loads, and out-of-order responses are dropped.
 */
export function useAsync<T>(load: () => Promise<T>) {
  const [attempt, setAttempt] = useState(0);
  const [state, setState] = useState<{
    source: (() => Promise<T>) | null;
    attempt: number;
    data: T | null;
    error: string | null;
  }>({ source: null, attempt: 0, data: null, error: null });

  useEffect(() => {
    let current = true;
    load().then(
      (data) => current && setState({ source: load, attempt, data, error: null }),
      (cause: unknown) =>
        current &&
        setState((previous) => ({
          source: load,
          attempt,
          data: previous.data,
          error: cause instanceof Error ? cause.message : "Something went wrong.",
        })),
    );
    return () => {
      current = false;
    };
  }, [load, attempt]);

  const retry = useCallback(() => setAttempt((n) => n + 1), []);
  const loading = state.source !== load || state.attempt !== attempt;
  return { data: state.data, error: loading ? null : state.error, loading, retry };
}
