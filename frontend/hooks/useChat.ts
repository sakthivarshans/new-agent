"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, streamChat, ApiError } from "@/services/api";
import type { ChatMessage, ConversationSummary, DocumentInfo, NoteEvent, StepEvent, StreamEvent } from "@/types";

export interface UploadState { id: string; name: string; status: "uploading" | "error"; error?: string; }

export function useChat() {
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [pendingDocs, setPendingDocs] = useState<DocumentInfo[]>([]);
  const [uploads, setUploads] = useState<UploadState[]>([]);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const lastSent = useRef<{ text: string; docs: string[] } | null>(null);

  const refresh = useCallback(async () => {
    try { setConversations(await api.listConversations()); } catch (e) { setNotice((e as Error).message); }
  }, []);
  useEffect(() => { refresh(); }, [refresh]);

  const ensureConversation = useCallback(async (): Promise<string> => {
    if (activeId) return activeId;
    const c = await api.createConversation();
    setActiveId(c.id);
    return c.id;
  }, [activeId]);

  const newChat = useCallback(() => {
    if (busy) return;
    setActiveId(null); setMessages([]); setPendingDocs([]); setUploads([]); setNotice(null);
  }, [busy]);

  const select = useCallback(async (id: string) => {
    if (busy) return;
    try {
      const c = await api.getConversation(id);
      setActiveId(id); setMessages(c.messages); setPendingDocs([]); setUploads([]); setNotice(null);
    } catch (e) { setNotice((e as Error).message); }
  }, [busy]);

  const remove = useCallback(async (id: string) => {
    try {
      await api.deleteConversation(id);
      if (id === activeId) { setActiveId(null); setMessages([]); setPendingDocs([]); }
      await refresh();
    } catch (e) { setNotice((e as Error).message); }
  }, [activeId, refresh]);

  const upload = useCallback(async (files: File[]) => {
    setNotice(null);
    for (const file of files) {
      const tmp = `up_${Math.random().toString(36).slice(2)}`;
      if (!file.name.toLowerCase().endsWith(".pdf")) {
        setUploads((u) => [...u, { id: tmp, name: file.name, status: "error", error: "Only PDF files are supported." }]);
        continue;
      }
      setUploads((u) => [...u, { id: tmp, name: file.name, status: "uploading" }]);
      try {
        const cid = await ensureConversation();
        const doc = await api.uploadDocument(cid, file);
        setPendingDocs((d) => [...d, doc]);
        setUploads((u) => u.filter((x) => x.id !== tmp));
        refresh();
      } catch (e) {
        const msg = e instanceof ApiError ? e.message : "Upload failed.";
        setUploads((u) => u.map((x) => (x.id === tmp ? { ...x, status: "error", error: msg } : x)));
      }
    }
  }, [ensureConversation, refresh]);

  const dismissUpload = (id: string) => setUploads((u) => u.filter((x) => x.id !== id));
  const removePending = (id: string) => setPendingDocs((d) => d.filter((x) => x.id !== id));

  const send = useCallback(async (text: string, docIds?: string[]) => {
    const body = text.trim();
    if (!body || busy) return;
    const docs = docIds ?? pendingDocs.map((d) => d.id);
    lastSent.current = { text: body, docs };
    setBusy(true); setNotice(null);
    const live: { events: Map<string, StepEvent>; notes: NoteEvent[] } = { events: new Map(), notes: [] };
    const liveId = "live_assistant";
    const showLive = () => setMessages((m) => {
      const base = m.filter((x) => x.id !== liveId);
      return [...base, { id: liveId, role: "assistant", content: "", pending: true,
        events: [...live.events.values()], notes: [...live.notes] }];
    });
    try {
      const cid = await ensureConversation();
      setPendingDocs([]);
      let final = false;
      const onEvent = (e: StreamEvent) => {
        if (e.event === "user_message") { setMessages((m) => [...m.filter((x) => x.id !== liveId), e.message]); showLive(); }
        else if (e.event === "step") { live.events.set(e.id, e); showLive(); }
        else if (e.event === "note") { live.notes.push(e); showLive(); }
        else if (e.event === "final") { final = true; setMessages((m) => [...m.filter((x) => x.id !== liveId), e.message]); }
      };
      await streamChat(cid, body, docs, onEvent);
      if (!final) throw new ApiError("The connection closed before the agents finished. Retry to continue.");
    } catch (e) {
      const msg = (e as Error).message;
      setMessages((m) => [...m.filter((x) => x.id !== liveId), {
        id: `err_${Date.now()}`, role: "assistant", content: msg, error: { message: msg, retryable: true } }]);
    } finally {
      setBusy(false); refresh();
    }
  }, [busy, pendingDocs, ensureConversation, refresh]);

  const retry = useCallback(() => {
    if (!lastSent.current || busy) return;
    const { text, docs } = lastSent.current;
    setMessages((m) => {
      const lastUser = [...m].reverse().find((x) => x.role === "user");
      return m.filter((x) => !(x.role === "assistant" && x.error) && x.id !== lastUser?.id);
    });
    send(text, docs);
  }, [busy, send]);

  return { conversations, activeId, messages, pendingDocs, uploads, busy, notice, setNotice,
           newChat, select, remove, upload, dismissUpload, removePending, send, retry };
}
