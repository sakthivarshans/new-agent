"use client";
import { useCallback, useEffect, useState } from "react";
import { api } from "@/services/api";
import { formatBytes } from "@/lib/format";
import type { HealthInfo } from "@/types";
import { X } from "./Icons";

function Row({ k, v, bad }: { k: string; v: string; bad?: boolean }) {
  return <div className="flex justify-between gap-4 border-b border-line/60 py-2 text-sm"><span className="text-muted">{k}</span><span className={`text-right font-medium ${bad ? "text-bad" : ""}`}>{v}</span></div>;
}

export default function SettingsModal({ onClose }: { onClose: () => void }) {
  const [h, setH] = useState<HealthInfo | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const check = useCallback(async () => {
    setLoading(true); setErr(null);
    try { setH(await api.health()); } catch (e) { setH(null); setErr((e as Error).message); } finally { setLoading(false); }
  }, []);
  useEffect(() => { check(); }, [check]);
  useEffect(() => { const f = (e: KeyboardEvent) => e.key === "Escape" && onClose(); window.addEventListener("keydown", f); return () => window.removeEventListener("keydown", f); }, [onClose]);

  const tools = h?.llm.supports_tools;
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-ink/40 p-4" onClick={onClose}>
      <div role="dialog" aria-modal aria-label="Settings" className="w-full max-w-md rounded-2xl bg-panel p-5 shadow-xl" onClick={(e) => e.stopPropagation()}>
        <div className="mb-3 flex items-center justify-between">
          <h2 className="font-serif text-xl font-semibold">Settings & status</h2>
          <button onClick={onClose} aria-label="Close" className="text-muted hover:text-ink"><X /></button>
        </div>
        {err && <p role="alert" className="rounded-lg bg-badsoft px-3 py-2 text-sm text-bad">{err}</p>}
        {h && (
          <div>
            <Row k="Brain model" v={h.llm.model} />
            <Row k="OpenRouter API key" v={h.llm.configured ? "configured" : "missing - set OPENROUTER_API_KEY"} bad={!h.llm.configured} />
            <Row k="Tool calling" v={!h.llm.configured ? "unknown" : tools === true ? "supported" : tools === false ? "NOT supported by this model" : "could not be verified"} bad={tools === false} />
            <Row k="PaddleOCR service" v={h.ocr.reachable ? (h.ocr.model_loaded ? `ready (${h.ocr.engine})` : "running, model not loaded") : "unreachable"} bad={!h.ocr.reachable || !h.ocr.model_loaded} />
            {h.ocr.error && <p className="py-1 text-xs text-bad">{h.ocr.error}</p>}
            <Row k="Max PDF size" v={formatBytes(h.limits.max_file_size)} />
            <Row k="Max PDF pages" v={String(h.limits.max_pdf_pages)} />
            <Row k="Data retention" v={`${h.retention_days} days`} />
          </div>
        )}
        <div className="mt-4 flex justify-end gap-2">
          <button onClick={check} disabled={loading} className="rounded-lg border border-line px-3 py-2 text-sm font-medium hover:border-accent disabled:opacity-60">{loading ? "Checking…" : "Check again"}</button>
          <button onClick={onClose} className="rounded-lg bg-accent px-3 py-2 text-sm font-medium text-white hover:bg-accent-dark">Done</button>
        </div>
      </div>
    </div>
  );
}
