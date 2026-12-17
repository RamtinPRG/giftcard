import type { ReactNode } from "react";
import { RefreshCw } from "lucide-react";
import { label } from "./api";

export function Page({ title, description, children }: {
  title: string; description?: string; children: ReactNode;
}) {
  return <section className="page">
    <header className="page-heading"><h1>{title}</h1>{description && <p>{description}</p>}</header>
    {children}
  </section>;
}

export function Panel({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <div className={`panel ${className}`}>{children}</div>;
}

export function ErrorNotice({ error, retry }: { error: unknown; retry?: () => void }) {
  if (!error) return null;
  return <div className="notice error" role="alert">
    <span>{error instanceof Error ? error.message : "Something went wrong"}</span>
    {retry && <button type="button" className="secondary" onClick={retry}><RefreshCw size={15}/> Retry</button>}
  </div>;
}
export function Loading() { return <p role="status" className="muted">Loading…</p>; }
export function Status({ value }: { value: string }) {
  return <span className={`status status-${value}`}>{label(value)}</span>;
}
