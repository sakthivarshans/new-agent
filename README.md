# Agentic PDF Extractor

Upload **any PDF** in a chat UI and tell the agents what you need. They read the pages with PaddleOCR, rebuild the
tables from text positions (layout is auto-detected, no fixed schema), validate every record, and give you the extracted
content plus a real, downloadable **CSV**.

```
 Browser (Next.js)  --REST/SSE-->  Backend (FastAPI + LangGraph)  --HTTP-->  PaddleOCR service (FastAPI)
                                        │
                  Brain LLM (Claude Haiku 5.5 via OpenRouter, tool calling)
                                        │  chooses tools
              ┌─────────────────────────┼──────────────────────────┐
     PDF Extraction Agent        Validation Agent          CSV Generation Agent
```

**LLM = brain · PDF Extraction Agent = worker · PaddleOCR = independent service · Validation Agent = QC · CSV Agent = output.**

## How the agentic loop works
`backend/app/workflows/pdf_workflow.py` is a LangGraph graph: `START → brain → (tools → brain)* → finalize → END`.
* **brain** – calls OpenRouter with the system prompt (`agents/prompts.py`) and the tool schemas. The model decides what to do.
* **tools** – executes the model's tool calls through the **tool registry** (`tools/registry.py`, `tools/pdf_tools.py`):
  `list_documents`, `inspect_document`, `extract_pdf_content`, `validate_extracted_records`, `generate_csv`,
  `get_extraction_status`, `get_document_text`. Each runs a real agent/service and returns a compact JSON result.
  Add a new capability by registering one more `ToolSpec`.
* **finalize** – builds the UI payload (counts, CSV preview, content, warnings). The shared state has all fields from the spec
  (`conversation_id … final_response`).
* Plain chat ("what can you do?") takes no tool path. Order is enforced where it matters (e.g. `generate_csv` refuses
  un-validated data; the model is told to retry once at 300 DPI when validation suggests it). A step cap prevents loops.
* If the model can't do tool calling the app **fails with a clear message** (no hidden hard-coded pipeline). `GET /api/health`
  checks OpenRouter's catalogue for tool support of the configured model.

### Accuracy design
* PaddleOCR text is never rewritten. Tables are rebuilt from **bounding boxes** (row grouping by vertical proximity, column
  bands from horizontal projection), not from OCR reading order; several tables on one page stay separate.
* The LLM only *labels columns / picks header rows* (and judges table relevance); every cell value is verbatim OCR text.
* Wrapped cell text is merged into the row above only when very close, and that record gets `repaired = Yes`.
* Validation flags (never fixes): low OCR confidence, missing values in mostly-filled columns, barcode non-numeric / wrong
  length / failed GTIN checksum, price & percentage format, code-shape deviations, single-cell rows, possible duplicates
  (kept, not removed). Flagged rows get `needs_review = Yes` and a `review_reason`.
* Every page is reported: processed, text-only (no table), skipped (blank) or failed – with the reason.
* No claim of 100 % accuracy anywhere; you see exactly how many records need review and why.

### CSV
Columns = the detected table columns (union across tables, or one file per table on request) + `source_table, page,
verified_by, repaired, needs_review, review_reason`. Written with Python's `csv` module (all cells are strings, quotes/commas/
newlines escaped), UTF-8 with BOM so Excel reads it correctly. If a PDF has no tables, you get a text-lines CSV
(`page, line_number, text`). **Excel note:** Excel itself drops leading zeros of numeric-looking cells when double-clicking a
CSV; the file contains them. Import via *Data → From Text/CSV* and set the column type to Text.

## Requirements
Python 3.10+ (tested 3.12), Node 18+ (tested 22). Pinned versions: `backend/requirements.txt`,
`paddleocr-service/requirements.txt`, `frontend/package.json`.

## Install & run locally (uvicorn, no Docker)
```bash
cp .env.example .env        # put your OPENROUTER_API_KEY in .env

# 1) OCR service (own virtualenv, heavy deps)
cd paddleocr-service
python -m venv .venv && source .venv/bin/activate
python -m pip install paddlepaddle==3.0.0 -i https://www.paddlepaddle.org.cn/packages/stable/cpu/   # CPU. GPU: see Paddle docs
pip install -r requirements.txt
uvicorn ocr_service.main:app --port 8001      # first start downloads the models (cached in ~/.paddlex)

# 2) Backend (new terminal)
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --port 8000 --reload

# 3) Frontend (new terminal)
cd frontend
cp .env.local.example .env.local
npm install && npm run dev                    # http://localhost:3000
```
`scripts/dev.sh` starts all three (set `OCR_PY` / `BACKEND_PY` to the venv pythons). Open **Settings** in the UI to see
whether the OCR service, API key and tool calling are OK.
Reuse your existing PaddleOCR setup by putting its constructor arguments as JSON in `OCR_MODEL_CONFIGURATION`.
GPU: install the GPU build of `paddlepaddle` and add `"device": "gpu"` to that JSON; CPU needs nothing.

### Production notes
Run each service under a process manager (`uvicorn --workers 1` for the OCR service – one model instance; backend can scale
only with shared storage since conversation locks/state are per process), put a reverse proxy with TLS in front, set
`FRONTEND_URL` to the real origin, `NEXT_PUBLIC_API_URL` at build time (`npm run build && npm start`), keep `data/` on
persistent disk. Uploaded files, outputs and conversations are deleted after `RETENTION_DAYS`.

## Configuration
See `.env.example` (every variable commented). Key ones: `OPENROUTER_API_KEY`, `OPENROUTER_MODEL`
(default `anthropic/claude-haiku-5.5`), `PADDLEOCR_SERVICE_URL`, `OCR_MODEL_CONFIGURATION`, `MAX_FILE_SIZE`,
`MAX_PDF_PAGES`, `REQUEST_TIMEOUT`, `LOW_CONFIDENCE_THRESHOLD`, `VALIDATION_RULES`.

## API
Backend (`:8000`)
| Method & path | Purpose |
|---|---|
| `GET /api/health` | OCR reachability/model, LLM key + tool-support check, limits |
| `GET/POST /api/conversations` | list / create |
| `GET/DELETE /api/conversations/{id}` | load (messages, documents) / delete incl. files |
| `POST /api/conversations/{id}/documents` | multipart PDF upload → `{id,name,size,pages}` (415 non-PDF, 413 too big/long, 422 password, 400 corrupt) |
| `POST /api/conversations/{id}/chat` | body `{message, document_ids}` → **SSE**: `user_message`, `step` (agent events, same `id` = update), `note`, `final` |
| `GET /api/conversations/{id}/files/{file_id}` | download CSV |
| `GET /api/conversations/{id}/files/{file_id}/preview?limit=` | CSV rows read back from the file |
| `GET /api/conversations/{id}/extractions/{eid}/content` | full page text |

OCR service (`:8001`)
| Method & path | Purpose |
|---|---|
| `GET /health` | model state |
| `POST /ocr/extract` (multipart `file, document_id, pages="all"\|"1-3,5", dpi`; `?wait=true` optional) | starts a job → `202 {job_id,total_pages}` |
| `GET /ocr/status/{job_id}` | `queued/running/completed/failed`, progress, and the result: pages → `elements[{text,bbox,polygon,confidence}]`, `width/height/render_dpi`, `tables` (only if the engine reports them), `failed_pages` |

## Tests
```bash
cd backend && python -m pytest                 # unit + agent + LangGraph + API tests
cd paddleocr-service && python -m pytest       # OCR service tests
pytest                                         # (project root) cross-service end-to-end
# live: real PaddleOCR (+ real OpenRouter brain if key set); services must be running
LIVE_PDF=/path/to/testing3.pdf pytest tests/integration/test_live_services.py -s
```
Unit tests use a TEST-ONLY engine that reads a PDF's text layer instead of PaddleOCR, and a scripted brain instead of the
real LLM (clearly marked in `backend/tests/helpers.py`).

## Verified here vs. not verified
Verified by running (Python 3.12, Node 22): all backend, OCR-service and cross-service tests; frontend `tsc` and `next build`;
real `uvicorn` start-up of both Python services (upload, rejection, SSE, graceful "no API key" and "OCR down" errors).
**Not verified** (not possible in the build sandbox): real PaddleOCR inference (models can't be downloaded there), a real
OpenRouter call to Haiku 5.5, a browser run of the UI, and `testing3.pdf` / `0554cce0_testing3.csv` (not attached to the
conversation, so no comparison against the reference CSV was done). Use the live test above and compare against your CSV.
Docker was intentionally left out (you chose uvicorn).
