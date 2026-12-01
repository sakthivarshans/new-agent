"use client";
import { useEffect, useRef, useState } from "react";
import Sidebar from "./Sidebar";
import Composer from "./Composer";
import MessageItem from "./MessageItem";
import SettingsModal from "./SettingsModal";
import { Menu, Logo } from "./Icons";
import { useChat } from "@/hooks/useChat";

const SUGGESTIONS = [
  "Extract all the content from this PDF and give me a CSV file.",
  "Convert every table in this PDF into a CSV, one file per table.",
  "Extract only the tables and tell me which records need review.",
];

export default function App() {
  const chat = useChat();
  const [sidebar, setSidebar] = useState(false);
  const [settings, setSettings] = useState(false);
  const [drag, setDrag] = useState(false);
  const [prefill, setPrefill] = useState<string | undefined>();
  const bottom = useRef<HTMLDivElement>(null);

  useEffect(() => { bottom.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [chat.messages]);

  const onDrop = (e: React.DragEvent) => {
    e.preventDefault(); setDrag(false);
    const files = Array.from(e.dataTransfer.files);
    if (files.length) chat.upload(files);
  };

  return (
    <div className="flex h-screen overflow-hidden"
         onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={(e) => { if (e.currentTarget === e.target) setDrag(false); }} onDrop={onDrop}>
      <Sidebar conversations={chat.conversations} activeId={chat.activeId} busy={chat.busy} open={sidebar}
               onClose={() => setSidebar(false)} onNew={chat.newChat} onSelect={chat.select} onDelete={chat.remove} onSettings={() => setSettings(true)} />
      <main className="relative flex min-w-0 flex-1 flex-col">
        <header className="flex items-center gap-2 border-b border-line px-3 py-2 md:hidden">
          <button onClick={() => setSidebar(true)} aria-label="Open sidebar" className="rounded p-1.5 hover:bg-ledger"><Menu /></button>
          <Logo /><span className="font-serif font-semibold">Extractor</span>
        </header>
        {chat.notice && (
          <div role="alert" className="mx-auto mt-3 flex w-full max-w-3xl items-center justify-between rounded-lg bg-badsoft px-3 py-2 text-sm text-bad">
            <span>{chat.notice}</span><button onClick={() => chat.setNotice(null)} className="text-xs underline">Dismiss</button>
          </div>
        )}
        <div className="scroll-thin flex-1 overflow-y-auto">
          {chat.messages.length === 0 ? (
            <div className="mx-auto flex min-h-full max-w-2xl flex-col justify-center px-6 py-10">
              <h1 className="font-serif text-4xl font-semibold leading-tight tracking-tight">Drop in a PDF. Get the content and a CSV.</h1>
              <p className="mt-3 max-w-xl text-[15px] leading-relaxed text-muted">
                Any layout works. A team of agents reads the pages with PaddleOCR, finds the tables, checks every record,
                and flags what it is unsure about instead of guessing.
              </p>
              <div className="mt-6 flex flex-col gap-2">
                {SUGGESTIONS.map((s) => (
                  <button key={s} onClick={() => setPrefill(s + " ")} className="rounded-xl border border-line bg-panel px-4 py-3 text-left text-sm hover:border-accent">{s}</button>
                ))}
              </div>
            </div>
          ) : (
            <div className="mx-auto w-full max-w-3xl space-y-6 px-4 py-6">
              {chat.messages.map((m) => <MessageItem key={m.id} m={m} cid={chat.activeId} onRetry={chat.retry} />)}
              <div ref={bottom} />
            </div>
          )}
        </div>
        <Composer busy={chat.busy} pendingDocs={chat.pendingDocs} uploads={chat.uploads} initialText={prefill}
                  onSend={(t) => { setPrefill(undefined); chat.send(t); }} onFiles={chat.upload}
                  onRemoveDoc={chat.removePending} onDismissUpload={chat.dismissUpload} />
        {drag && (
          <div className="pointer-events-none absolute inset-3 z-20 flex items-center justify-center rounded-2xl border-2 border-dashed border-accent bg-accent-soft/80">
            <p className="font-serif text-xl font-semibold text-accent-dark">Drop your PDF to upload it</p>
          </div>
        )}
      </main>
      {settings && <SettingsModal onClose={() => setSettings(false)} />}
    </div>
  );
}
