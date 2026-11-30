import { useEffect, useState } from "react";
import { endpoints } from "./api";
import { Queue } from "./Queue";
import { Summary } from "./Summary";
import { TodoList } from "./TodoList";
import { useApi } from "./useApi";

const LIVE_MS = 2000;
const IDLE_MS = 5000;

export function QueuePage() {
  const [refresh, setRefresh] = useState(0);
  const run = useApi(endpoints.latestRun, refresh);
  // Follow a run closely while it goes, and look for a new one when idle.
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
      {!(run instanceof Error) && <TodoList run={run} />}
      <Summary refresh={refresh} />
      <Queue refresh={refresh} />
    </>
  );
}
