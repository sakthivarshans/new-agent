"use client";
import { useState } from "react";
import { api } from "@/services/api";
import type { CsvPreviewData } from "@/types";

export default function CsvPreview({ cid, preview }: { cid: string; preview: CsvPreviewData }) {
  const [data, setData] = useState(preview);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const reviewIdx = data.columns.indexOf("needs_review");
  const more = data.total_rows > data.rows.length;

  const loadMore = async () => {
    if (!preview.file_id) return;
    setLoading(true); setErr(null);
    try { setData({ ...(await api.preview(cid, preview.file_id, 300)), file_id: preview.file_id }); }
    catch (e) { setErr((e as Error).message); } finally { setLoading(false); }
  };

  return (
    <div>
      <div className="scroll-thin max-h-96 overflow-auto rounded-lg border border-line">
        <table className="min-w-full border-collapse text-left text-xs">
          <thead className="sticky top-0 bg-ledger">
            <tr>{data.columns.map((c, i) => <th key={i} className="whitespace-nowrap border-b border-line px-2.5 py-2 font-semibold">{c}</th>)}</tr>
          </thead>
          <tbody>
            {data.rows.map((r, ri) => (
              <tr key={ri} className={reviewIdx >= 0 && r[reviewIdx] === "Yes" ? "bg-warnsoft" : ri % 2 ? "bg-paper" : ""}>
                {data.columns.map((_, ci) => (
                  <td key={ci} className="max-w-[18rem] truncate border-b border-line/60 px-2.5 py-1.5" title={r[ci]}>{r[ci]}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="mt-2 flex items-center justify-between text-xs text-muted">
        <span>Showing {data.rows.length} of {data.total_rows} rows{reviewIdx >= 0 ? " · highlighted rows need review" : ""}</span>
        {more && <button onClick={loadMore} disabled={loading} className="font-medium text-accent hover:underline disabled:opacity-60">{loading ? "Loading…" : "Show more rows"}</button>}
      </div>
      {err && <p role="alert" className="mt-1 text-xs text-bad">{err}</p>}
    </div>
  );
}
