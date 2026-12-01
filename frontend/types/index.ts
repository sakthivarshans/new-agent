export interface DocumentInfo { id: string; name: string; size: number; pages: number; }

export interface StepEvent {
  event: "step"; id: string; agent: string; message: string; status: "running" | "done" | "error";
  detail?: string; tool?: string; progress?: { done: number; total: number }; ts: string;
}
export interface NoteEvent { event: "note"; id: string; agent: string; text: string; }

export interface ResultFile { file_id: string; filename: string; rows: number; columns: string[]; download_url: string; }
export interface CsvPreviewData { file_id?: string; filename?: string; columns: string[]; rows: string[][]; total_rows: number; }
export interface ContentPage { page: number; text: string; tables: string[]; truncated: boolean; }

export interface ExtractionResult {
  kind: "extraction"; extraction_id: string; document_name: string; ocr_engine: string;
  pages_total: number; pages_processed: number; tables: number;
  records_extracted: number; records_validated: number | null; records_needing_review: number | null;
  review_reasons: Record<string, number>; files: ResultFile[]; preview: CsvPreviewData | null;
  content: ContentPage[]; warnings: string[]; source: string | null;
}

export interface ChatMessage {
  id: string; role: "user" | "assistant"; content: string; created_at?: string;
  attachments?: DocumentInfo[]; events?: StepEvent[]; notes?: NoteEvent[]; result?: ExtractionResult | null;
  error?: { message: string; retryable: boolean; code?: string } | null; pending?: boolean;
}

export interface ConversationSummary { id: string; title: string; updated_at: string; document_count: number; message_count: number; }
export interface Conversation { id: string; title: string; messages: ChatMessage[]; documents: DocumentInfo[]; }

export interface HealthInfo {
  status: string;
  ocr: { reachable: boolean; status?: string; model_loaded?: boolean; engine?: string; error?: string };
  llm: { configured: boolean; model: string; model_found?: boolean | null; supports_tools?: boolean | null };
  limits: { max_file_size: number; max_pdf_pages: number }; retention_days: number;
}

export type StreamEvent =
  | StepEvent | NoteEvent
  | { event: "user_message"; message: ChatMessage }
  | { event: "final"; message: ChatMessage };
