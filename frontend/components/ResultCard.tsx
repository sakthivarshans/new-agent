"use client";
import { useState } from "react";
import { Download, FileIcon } from "./Icons";
import CsvPreview from "./CsvPreview";
import { api } from "@/services/api";
import type { ExtractionResult } from "@/types";

function Stat({ label, value, tone }: { label: string; value: string | number; tone?: "warn" }) {
  return (
    <div className="rounded-lg bg-ledger px-3 py-2">
      <div className={`text-xl font-semibold tabular-nums ${tone === "warn" ? "text-warn" : ""}`}>{value}</div>
      <div className="text-xs text-muted">{label}</div>
    </div>
  );
}

export default function ResultCard({ result, cid }: { result: ExtractionResult; cid: string }) {
  const [tab, setTab] = useState<"csv" | "content">(result.preview ? "csv" : "content");
  const hasFiles = result.files.length > 0;
  const review = result.records_needing_review;
  return (
    <section className="mt-3 rounded-xl border border-line bg-panel p-4" aria-label="Extraction result">
      <h3 className="mb-3 font-serif text-lg font-semibold">
        {hasFiles ? (review ? "Extraction completed - some records need review" : "Extraction completed") : "Content extracted"}
      </h3>
      <div className="mb-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
        <Stat label={`pages processed of ${result.pages_total}`} value={result.pages_processed} />
        <Stat label={result.source === "text_lines" ? "text lines exported" : "records extracted"} value={result.records_extracted} />
        <Stat label="records validated" value={result.records_validated ?? "–"} />
        <Stat label="need manual review" value={review ?? "–"} tone={review ? "warn" : undefined} />
      </div>
      {Object.keys(result.review_reasons).length > 0 && (
        <p className="mb-3 text-xs text-muted">Main review reasons: {Object.entries(result.review_reasons).map(([k, v]) => `${k} (${v})`).join("; ")}</p>
      )}
      {result.warnings.length > 0 && (
        <details className="mb-3 rounded-lg bg-warnsoft px-3 py-2 text-xs">
          <summary className="cursor-pointer font-medium text-warn">{result.warnings.length} page note{result.warnings.length === 1 ? "" : "s"}</summary>
          <ul className="mt-1 list-disc pl-4">{result.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>
        </details>
      )}
      {hasFiles && (
        <div className="mb-3 flex flex-wrap gap-2">
          {result.files.map((f) => (
            <a key={f.file_id} href={api.fileUrl(f.download_url)} download={f.filename}
               className="flex items-center gap-2 rounded-lg bg-accent px-3 py-2 text-sm font-medium text-white hover:bg-accent-dark">
              <Download className="h-4 w-4" /> Download CSV
              <span className="flex items-center gap-1 text-xs font-normal text-white/80"><FileIcon className="h-3.5 w-3.5" />{f.filename} · {f.rows} rows</span>
            </a>
          ))}
        </div>
      )}
      <div role="tablist" className="mb-2 flex gap-4 border-b border-line text-sm">
        {result.preview && <button role="tab" aria-selected={tab === "csv"} onClick={() => setTab("csv")} className={`-mb-px border-b-2 pb-2 ${tab === "csv" ? "border-accent font-medium" : "border-transparent text-muted"}`}>CSV preview</button>}
        <button role="tab" aria-selected={tab === "content"} onClick={() => setTab("content")} className={`-mb-px border-b-2 pb-2 ${tab === "content" ? "border-accent font-medium" : "border-transparent text-muted"}`}>Extracted content</button>
      </div>
      {tab === "csv" && result.preview && <CsvPreview cid={cid} preview={result.preview} />}
      {tab === "content" && (
        <div className="scroll-thin max-h-96 space-y-2 overflow-auto">
          {result.content.length === 0 && <p className="text-sm text-muted">No text was extracted.</p>}
          {result.content.map((p, i) => (
            <details key={p.page} open={i === 0} className="rounded-lg border border-line">
              <summary className="cursor-pointer px-3 py-2 text-sm font-medium">Page {p.page}{p.tables.length ? ` · ${p.tables.length} table${p.tables.length === 1 ? "" : "s"}` : ""}</summary>
              <pre className="scroll-thin overflow-x-auto whitespace-pre-wrap border-t border-line px-3 py-2 text-xs leading-relaxed">{p.text}{p.truncated ? "\n[truncated]" : ""}</pre>
            </details>
          ))}
        </div>
      )}
    </section>
  );
}
