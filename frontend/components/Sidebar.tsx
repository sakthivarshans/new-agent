"use client";
import { Gear, Logo, Plus, Trash, X } from "./Icons";
import { timeAgo } from "@/lib/format";
import type { ConversationSummary } from "@/types";

interface Props {
  conversations: ConversationSummary[]; activeId: string | null; busy: boolean; open: boolean;
  onClose: () => void; onNew: () => void; onSelect: (id: string) => void; onDelete: (id: string) => void; onSettings: () => void;
}

export default function Sidebar({ conversations, activeId, busy, open, onClose, onNew, onSelect, onDelete, onSettings }: Props) {
  return (
    <>
      {open && <div className="fixed inset-0 z-30 bg-ink/30 md:hidden" onClick={onClose} aria-hidden />}
      <aside className={`fixed inset-y-0 left-0 z-40 flex w-72 flex-col bg-side border-r border-line transition-transform md:static md:translate-x-0 ${open ? "translate-x-0" : "-translate-x-full"}`}
             aria-label="Conversations">
        <div className="flex items-center justify-between px-4 pt-4">
          <div className="flex items-center gap-2.5">
            <Logo />
            <span className="font-serif text-lg font-semibold tracking-tight">Extractor</span>
          </div>
          <button onClick={onClose} className="rounded p-1 text-muted hover:text-ink md:hidden" aria-label="Close sidebar"><X /></button>
        </div>
        <div className="px-3 pt-4">
          <button onClick={() => { onNew(); onClose(); }} disabled={busy}
                  className="flex w-full items-center gap-2 rounded-lg border border-line bg-panel px-3 py-2 text-sm font-medium hover:border-accent disabled:opacity-50">
            <Plus /> New chat
          </button>
        </div>
        <div className="px-4 pb-1 pt-5 text-xs font-medium text-muted">Previous extraction sessions</div>
        <nav className="scroll-thin flex-1 overflow-y-auto px-2 pb-2">
          {conversations.length === 0 && <p className="px-2 py-3 text-sm text-muted">No conversations yet. Upload a PDF to begin.</p>}
          <ul>
            {conversations.map((c) => (
              <li key={c.id} className="group relative">
                <button onClick={() => { onSelect(c.id); onClose(); }} disabled={busy}
                        className={`w-full rounded-lg px-3 py-2 pr-9 text-left text-sm hover:bg-white/70 disabled:opacity-60 ${c.id === activeId ? "bg-white shadow-[inset_3px_0_0_#1E5C58]" : ""}`}
                        aria-current={c.id === activeId}>
                  <span className="block truncate font-medium">{c.title}</span>
                  <span className="block truncate text-xs text-muted">
                    {c.document_count} PDF{c.document_count === 1 ? "" : "s"} · {timeAgo(c.updated_at)}
                  </span>
                </button>
                <button onClick={() => onDelete(c.id)} disabled={busy} aria-label={`Delete ${c.title}`}
                        className="absolute right-2 top-2.5 rounded p-1 text-muted opacity-60 hover:text-bad focus:opacity-100 group-hover:opacity-100">
                  <Trash className="h-4 w-4" />
                </button>
              </li>
            ))}
          </ul>
        </nav>
        <div className="border-t border-line p-3">
          <button onClick={onSettings} className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-sm text-muted hover:bg-white/70 hover:text-ink">
            <Gear /> Settings
          </button>
        </div>
      </aside>
    </>
  );
}
