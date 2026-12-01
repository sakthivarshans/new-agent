"use client";
import { useState } from "react";
import { Check, X } from "./Icons";
import type { NoteEvent, StepEvent } from "@/types";

function Dot({ s }: { s: StepEvent["status"] }) {
  if (s === "running") return <span className="spinner mt-1" aria-label="running" />;
  if (s === "done") return <Check className="mt-0.5 h-4 w-4 text-good" />;
  return <X className="mt-0.5 h-4 w-4 text-bad" />;
}

export default function ExecutionTimeline({ events, notes, live }: { events: StepEvent[]; notes?: NoteEvent[]; live?: boolean }) {
  const [open, setOpen] = useState(false);
  if (!events.length) return null;
  const visible = live || open;
  const failed = events.some((e) => e.status === "error");
  const running = events.find((e) => e.status === "running");
  const summary = live && running ? running.message : failed ? "Agent activity (with errors)" : "Agent activity";
  return (
    <section className="mb-3 rounded-xl border border-line bg-ledger text-sm" aria-label="Agent execution">
      <button className="flex w-full items-center justify-between px-3 py-2 text-left" onClick={() => setOpen(!open)} disabled={live}
              aria-expanded={visible}>
        <span className="flex items-center gap-2 font-medium">
          {live && <span className="spinner" />}
          {summary}
        </span>
        <span className="text-xs text-muted">{events.length} step{events.length === 1 ? "" : "s"}{live ? "" : visible ? " · hide" : " · show"}</span>
      </button>
      {visible && (
        <ol className="space-y-2 border-t border-line px-3 py-3">
          {events.map((e) => (
            <li key={e.id} className="flex gap-2.5">
              <Dot s={e.status} />
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-baseline gap-x-2">
                  <span className="text-xs font-medium text-accent">{e.agent}</span>
                  <span className={e.status === "error" ? "text-bad" : ""}>{e.message}</span>
                </div>
                {e.detail && <div className="text-xs text-muted">{e.detail}</div>}
                {e.progress && e.progress.total > 0 && (
                  <div className="mt-1.5 flex items-center gap-2">
                    <div className="h-1.5 w-40 overflow-hidden rounded-full bg-line" role="progressbar" aria-valuemin={0} aria-valuemax={e.progress.total} aria-valuenow={e.progress.done}>
                      <div className="h-full bg-accent transition-all" style={{ width: `${(e.progress.done / e.progress.total) * 100}%` }} />
                    </div>
                    <span className="text-xs text-muted">{e.progress.done}/{e.progress.total} pages</span>
                  </div>
                )}
              </div>
            </li>
          ))}
          {notes?.map((n) => (
            <li key={n.id} className="border-l-2 border-accent/40 pl-3 text-xs italic text-muted">Plan: {n.text}</li>
          ))}
        </ol>
      )}
    </section>
  );
}
