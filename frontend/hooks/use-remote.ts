"use client";

import { useEffect, useState } from "react";

export interface RemoteState<T> {
  data: T | null;
  error: string | null;
  loading: boolean;
}

function isAbortError(error: unknown): boolean {
  return (
    typeof error === "object" &&
    error !== null &&
    "name" in error &&
    error.name === "AbortError"
  );
}

export function useRemote<T>(
  loader: (signal: AbortSignal) => Promise<T>,
  enabled = true,
): RemoteState<T> {
  const [result, setResult] = useState<{
    loader: (signal: AbortSignal) => Promise<T>;
    state: RemoteState<T>;
  }>(() => ({
    loader,
    state: { data: null, error: null, loading: true },
  }));

  useEffect(() => {
    if (!enabled) return;
    let current = true;
    const controller = new AbortController();
    loader(controller.signal)
      .then((data) => {
        if (current) {
          setResult({ loader, state: { data, error: null, loading: false } });
        }
      })
      .catch((error: unknown) => {
        if (!current || isAbortError(error)) return;
        setResult({
          loader,
          state: {
            data: null,
            error:
              error instanceof Error ? error.message : "An unexpected error occurred.",
            loading: false,
          },
        });
      });
    return () => {
      current = false;
      controller.abort();
    };
  }, [enabled, loader]);

  if (!enabled) return { data: null, error: null, loading: true };
  return result.loader === loader
    ? result.state
    : { data: null, error: null, loading: true };
}
