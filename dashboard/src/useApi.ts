import { useEffect, useState } from "react";
import { type Endpoint, get } from "./api";

interface Loaded<T> {
  path: string;
  value: T | Error;
}

// Data is kept across refreshes of the same path, but never shown for another
// path, so moving from one claim to the next never shows the last claim's data.
export function useApi<T>(
  endpoint: Endpoint<T>,
  refresh = 0,
): T | null | Error {
  const [loaded, setLoaded] = useState<Loaded<T> | null>(null);
  const { path } = endpoint;
  useEffect(() => {
    let current = true;
    get<T>({ path })
      .then((value) => {
        if (current) setLoaded({ path, value });
      })
      .catch((error: unknown) => {
        const value = error instanceof Error ? error : new Error(path);
        if (current) setLoaded({ path, value });
      });
    return () => {
      current = false;
    };
  }, [path, refresh]);
  return loaded?.path === path ? loaded.value : null;
}
