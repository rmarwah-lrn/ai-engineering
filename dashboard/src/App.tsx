import { useEffect, useState } from "react";
import { ClaimPage } from "./ClaimPage";
import { Queue } from "./Queue";

function route(): string {
  return window.location.hash.replace(/^#/, "") || "/";
}

export function App() {
  const [path, setPath] = useState(route);

  useEffect(() => {
    const onChange = () => {
      setPath(route());
    };
    window.addEventListener("hashchange", onChange);
    return () => {
      window.removeEventListener("hashchange", onChange);
    };
  }, []);

  const claimId = /^\/claims\/([\w-]+)$/.exec(path)?.[1];
  return (
    <>
      <nav className="top">
        <a className="brand" href="#/">
          UnderCover
        </a>
        <span className="tagline">Claims desk</span>
        <a href="#/">Queue</a>
      </nav>
      <main>{claimId ? <ClaimPage claimId={claimId} /> : <Queue />}</main>
    </>
  );
}
