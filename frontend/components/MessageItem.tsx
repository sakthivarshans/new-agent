"use client";
import { FileIcon } from "./Icons";
import ExecutionTimeline from "./ExecutionTimeline";
import ResultCard from "./ResultCard";
import { formatBytes } from "@/lib/format";
import type { ChatMessage } from "@/types";

function Text({ text }: { text: string }) {
  // minimal, safe rendering: paragraphs and "- " bullets (no HTML injection)
  const blocks = text.split(/\n{2,}/);
  return (
    <div className="prose-chat text-[15px]">
      {blocks.map((b, i) => {
        const lines = b.split("\n");
        if (lines.every((l) => /^\s*[-*] /.test(l))) return <ul key={i}>{lines.map((l, j) => <li key={j}>{l.replace(/^\s*[-*] /, "")}</li>)}</ul>;
        return <p key={i}>{lines.map((l, j) => <span key={j}>{l}{j < lines.length - 1 && <br />}</span>)}</p>;
      })}
    </div>
  );
}

export default function MessageItem({ m, cid, onRetry }: { m: ChatMessage; cid: string | null; onRetry: () => void }) {
  if (m.role === "user") {
    return (
      <div className="flex justify-end">
        <div className="max-w-[85%] rounded-2xl bg-accent-soft px-4 py-2.5">
          {m.attachments?.map((a) => (
            <div key={a.id} className="mb-1.5 flex items-center gap-2 rounded-md bg-white/70 px-2 py-1 text-xs">
              <FileIcon className="h-4 w-4 text-accent" /><span className="truncate font-medium">{a.name}</span>
              <span className="text-muted">{formatBytes(a.size)} · {a.pages} pp</span>
            </div>
          ))}
          <p className="whitespace-pre-wrap text-[15px]">{m.content}</p>
        </div>
      </div>
    );
  }
  return (
    <div className="max-w-full">
      <ExecutionTimeline events={m.events ?? []} notes={m.notes} live={m.pending} />
      {m.content && (m.error
        ? <div role="alert" className="rounded-xl bg-badsoft px-4 py-3 text-sm text-bad">
            <Text text={m.content} />
            {m.error.retryable && <button onClick={onRetry} className="mt-1 rounded-lg border border-bad/40 bg-white px-3 py-1.5 text-xs font-medium hover:bg-badsoft">Retry</button>}
          </div>
        : <Text text={m.content} />)}
      {m.result && cid && <ResultCard result={m.result} cid={cid} />}
    </div>
  );
}
