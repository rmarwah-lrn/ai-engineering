import { useEffect, useState } from "react";
import { Queue } from "./Queue";
import { Summary } from "./Summary";

const REFRESH_MS = 5000;

export function QueuePage() {
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    const timer = setInterval(() => {
      setRefresh((n) => n + 1);
    }, REFRESH_MS);
    return () => {
      clearInterval(timer);
    };
  }, []);

  return (
    <>
      <Summary refresh={refresh} />
      <Queue refresh={refresh} />
    </>
  );
}
