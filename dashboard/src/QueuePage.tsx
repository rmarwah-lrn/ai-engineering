import { useEffect, useState } from "react";
import { endpoints } from "./api";
import { Queue } from "./Queue";
import { RunPanel } from "./RunPanel";
import { Summary } from "./Summary";
import { useApi } from "./useApi";

const LIVE_MS = 2000;
const IDLE_MS = 5000;

export function QueuePage() {
  const [refresh, setRefresh] = useState(0);
  const run = useApi(endpoints.latestDispatch, refresh);
  // Follow a dispatch closely while it runs, and look for a new one when idle.
  const live =
    run !== null && !(run instanceof Error) && run.status === "running";

  useEffect(() => {
    const timer = setInterval(
      () => {
        setRefresh((n) => n + 1);
      },
      live ? LIVE_MS : IDLE_MS,
    );
    return () => {
      clearInterval(timer);
    };
  }, [live]);

  return (
    <>
      {run instanceof Error ? (
        <p role="alert">{run.message}</p>
      ) : (
        <RunPanel
          run={run}
          onStarted={() => {
            setRefresh((n) => n + 1);
          }}
        />
      )}
      <Summary refresh={refresh} />
      <Queue refresh={refresh} />
    </>
  );
}
