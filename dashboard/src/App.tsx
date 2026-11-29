import { useEffect, useState } from "react";
import { ClaimPage } from "./ClaimPage";
import { Instructions } from "./Instructions";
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

  return (
    <>
      <nav className="top">
        <a className="brand" href="#/">
          UnderCover
        </a>
        <span className="tagline">Claims desk</span>
        <a href="#/">Queue</a>
        <a href="#/instructions">Instructions</a>
      </nav>
      <main>
        <Page path={path} />
      </main>
    </>
  );
}

function Page({ path }: Readonly<{ path: string }>) {
  if (path === "/instructions") return <Instructions />;
  const claimId = /^\/claims\/([\w-]+)$/.exec(path)?.[1];
  return claimId ? <ClaimPage claimId={claimId} /> : <Queue />;
}
