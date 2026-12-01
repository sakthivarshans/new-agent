import type { ChatMessage, Conversation, ConversationSummary, CsvPreviewData, DocumentInfo, HealthInfo, StreamEvent } from "@/types";

export const API_URL = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/$/, "");

export class ApiError extends Error {
  constructor(message: string, public status = 0) { super(message); }
}

async function parseError(res: Response): Promise<ApiError> {
  let msg = `Request failed (${res.status})`;
  try { const j = await res.json(); if (j.detail) msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch { /* ignore */ }
  return new ApiError(msg, res.status);
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try { res = await fetch(`${API_URL}${path}`, init); }
  catch { throw new ApiError("Cannot reach the backend. Is it running on " + API_URL + "?"); }
  if (!res.ok) throw await parseError(res);
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}

export const api = {
  health: () => req<HealthInfo>("/api/health"),
  listConversations: () => req<ConversationSummary[]>("/api/conversations"),
  createConversation: () => req<Conversation>("/api/conversations", { method: "POST" }),
  getConversation: (id: string) => req<Conversation>(`/api/conversations/${id}`),
  deleteConversation: (id: string) => req<void>(`/api/conversations/${id}`, { method: "DELETE" }),
  uploadDocument: (cid: string, file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return req<DocumentInfo>(`/api/conversations/${cid}/documents`, { method: "POST", body: fd });
  },
  preview: (cid: string, fileId: string, limit = 200) =>
    req<CsvPreviewData>(`/api/conversations/${cid}/files/${fileId}/preview?limit=${limit}`),
  fileUrl: (downloadUrl: string) => `${API_URL}${downloadUrl}`,
};

/** POST + Server-Sent Events over fetch (EventSource cannot POST). */
export async function streamChat(cid: string, message: string, documentIds: string[],
                                 onEvent: (e: StreamEvent) => void, signal?: AbortSignal): Promise<void> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}/api/conversations/${cid}/chat`, {
      method: "POST", headers: { "Content-Type": "application/json" }, signal,
      body: JSON.stringify({ message, document_ids: documentIds }),
    });
  } catch { throw new ApiError("Cannot reach the backend. Is it running on " + API_URL + "?"); }
  if (!res.ok || !res.body) throw await parseError(res);
  const reader = res.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let idx: number;
    while ((idx = buf.indexOf("\n\n")) >= 0) {
      const block = buf.slice(0, idx); buf = buf.slice(idx + 2);
      const data = block.split("\n").filter((l) => l.startsWith("data:")).map((l) => l.slice(5).trim()).join("");
      if (data) { try { onEvent(JSON.parse(data) as StreamEvent); } catch { /* skip malformed */ } }
    }
  }
}

export type { ChatMessage };
