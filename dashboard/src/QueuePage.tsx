import { useEffect, useState } from "react";
import { endpoints } from "./api";
import { Queue } from "./Queue";
import { Summary } from "./Summary";
import { TodoList } from "./TodoList";
import { useApi } from "./useApi";

const POLL_MS = 2000;

export function QueuePage() {
  const [refresh, setRefresh] = useState(0);
  const run = useApi(endpoints.latestRun, refresh);
  // Follow a run while it goes: the to-do list, the summary and the queue.
  const live =
    run !== null && !(run instanceof Error) && run.status === "running";

  useEffect(() => {
    if (!live) return;
    const timer = setInterval(() => {
      setRefresh((n) => n + 1);
    }, POLL_MS);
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
