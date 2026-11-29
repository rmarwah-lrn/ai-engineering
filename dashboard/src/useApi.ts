import { useEffect, useState } from "react";
import { type Endpoint, get } from "./api";

export function useApi<T>(
  endpoint: Endpoint<T>,
  refresh = 0,
): T | null | Error {
  const [data, setData] = useState<T | null | Error>(null);
  const { path } = endpoint;
  useEffect(() => {
    let current = true;
    get<T>({ path })
      .then((value) => {
        if (current) setData(value);
      })
      .catch((error: unknown) => {
        if (current) setData(error instanceof Error ? error : new Error(path));
      });
    return () => {
      current = false;
    };
  }, [path, refresh]);
  return data;
}
