"use client";
import { useEffect, useRef, useState } from "react";
import { Clip, FileIcon, Send, X } from "./Icons";
import { formatBytes } from "@/lib/format";
import type { DocumentInfo } from "@/types";
import type { UploadState } from "@/hooks/useChat";

interface Props {
  busy: boolean; pendingDocs: DocumentInfo[]; uploads: UploadState[]; initialText?: string;
  onSend: (text: string) => void; onFiles: (files: File[]) => void; onRemoveDoc: (id: string) => void; onDismissUpload: (id: string) => void;
}

export default function Composer({ busy, pendingDocs, uploads, initialText, onSend, onFiles, onRemoveDoc, onDismissUpload }: Props) {
  const [text, setText] = useState("");
  const ta = useRef<HTMLTextAreaElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  useEffect(() => { if (initialText) { setText(initialText); ta.current?.focus(); } }, [initialText]);
  useEffect(() => {
    const el = ta.current; if (!el) return;
    el.style.height = "auto"; el.style.height = Math.min(el.scrollHeight, 200) + "px";
  }, [text]);

  const uploading = uploads.some((u) => u.status === "uploading");
  const canSend = !busy && !uploading && text.trim().length > 0;
  const submit = () => { if (!canSend) return; onSend(text); setText(""); };

  return (
    <div className="mx-auto w-full max-w-3xl px-4 pb-4">
      <div className="rounded-2xl border border-line bg-panel shadow-sm focus-within:border-accent">
        {(pendingDocs.length > 0 || uploads.length > 0) && (
          <div className="flex flex-wrap gap-2 px-3 pt-3">
            {pendingDocs.map((d) => (
              <span key={d.id} className="flex items-center gap-2 rounded-lg bg-accent-soft px-2.5 py-1.5 text-xs">
                <FileIcon className="h-4 w-4 text-accent" />
                <span className="max-w-[16rem] truncate font-medium">{d.name}</span>
                <span className="text-muted">{formatBytes(d.size)} · {d.pages} page{d.pages === 1 ? "" : "s"}</span>
                <button onClick={() => onRemoveDoc(d.id)} aria-label={`Remove ${d.name}`} className="text-muted hover:text-ink"><X className="h-3.5 w-3.5" /></button>
              </span>
            ))}
            {uploads.map((u) => (
              <span key={u.id} className={`flex items-center gap-2 rounded-lg px-2.5 py-1.5 text-xs ${u.status === "error" ? "bg-badsoft text-bad" : "bg-ledger"}`} role={u.status === "error" ? "alert" : undefined}>
                {u.status === "uploading" ? <span className="spinner" /> : null}
                <span className="max-w-[14rem] truncate font-medium">{u.name}</span>
                <span>{u.status === "uploading" ? "Uploading…" : u.error}</span>
                {u.status === "error" && <button onClick={() => onDismissUpload(u.id)} aria-label="Dismiss"><X className="h-3.5 w-3.5" /></button>}
              </span>
            ))}
          </div>
        )}
        <textarea ref={ta} rows={1} value={text} onChange={(e) => setText(e.target.value)}
                  onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submit(); } }}
                  placeholder={pendingDocs.length ? "Tell the agents what to extract…" : "Attach a PDF, then describe what you need…"}
                  aria-label="Message" className="block w-full resize-none bg-transparent px-4 py-3 text-[15px] outline-none placeholder:text-muted" />
        <div className="flex items-center justify-between px-2 pb-2">
          <button onClick={() => fileInput.current?.click()} className="flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-sm text-muted hover:bg-ledger hover:text-ink" aria-label="Attach PDF">
            <Clip /> Attach PDF
          </button>
          <input ref={fileInput} type="file" accept="application/pdf,.pdf" multiple hidden
                 onChange={(e) => { const f = Array.from(e.target.files ?? []); if (f.length) onFiles(f); e.target.value = ""; }} />
          <button onClick={submit} disabled={!canSend} aria-label="Send"
                  className="flex h-9 w-9 items-center justify-center rounded-lg bg-accent text-white hover:bg-accent-dark disabled:bg-line disabled:text-muted">
            <Send />
          </button>
        </div>
      </div>
      <p className="mt-2 text-center text-xs text-muted">OCR can make mistakes. Records the agents are unsure about are flagged for review.</p>
    </div>
  );
}
