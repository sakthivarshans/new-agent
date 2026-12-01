"""File-based storage. Everything is namespaced by conversation id so one conversation can
never read another one's files. Ids are validated before they touch the file system."""
from __future__ import annotations

import json
import re
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Optional

from ..config import Settings
from ..schemas.extraction import Extraction, now_iso

_ID = re.compile(r"^[A-Za-z0-9_\-]{3,64}$")


class StorageError(Exception):
    pass


def check_id(value: str, what: str = "id") -> str:
    if not isinstance(value, str) or not _ID.match(value):
        raise StorageError(f"Invalid {what}")
    return value


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class Storage:
    def __init__(self, settings: Settings):
        self.s = settings
        self._lock = threading.RLock()
        for p in (settings.uploads_path, settings.outputs_path, settings.conversations_path, settings.extractions_path):
            p.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------ conversations
    def _conv_file(self, cid: str) -> Path:
        return self.s.conversations_path / f"{check_id(cid, 'conversation id')}.json"

    def create_conversation(self, title: str = "New chat") -> dict:
        cid = new_id("c")
        conv = {"id": cid, "title": title, "created_at": now_iso(), "updated_at": now_iso(),
                "messages": [], "documents": []}
        self._write_json(self._conv_file(cid), conv)
        return conv

    def get_conversation(self, cid: str) -> Optional[dict]:
        f = self._conv_file(cid)
        if not f.exists():
            return None
        return json.loads(f.read_text(encoding="utf-8"))

    def save_conversation(self, conv: dict) -> None:
        conv["updated_at"] = now_iso()
        self._write_json(self._conv_file(conv["id"]), conv)

    def list_conversations(self) -> list[dict]:
        out = []
        for f in self.s.conversations_path.glob("*.json"):
            try:
                c = json.loads(f.read_text(encoding="utf-8"))
                out.append({"id": c["id"], "title": c.get("title", "New chat"), "updated_at": c.get("updated_at"),
                            "created_at": c.get("created_at"), "document_count": len(c.get("documents", [])),
                            "message_count": len(c.get("messages", []))})
            except Exception:
                continue
        return sorted(out, key=lambda c: c.get("updated_at") or "", reverse=True)

    def delete_conversation(self, cid: str) -> bool:
        f = self._conv_file(cid)
        existed = f.exists()
        with self._lock:
            f.unlink(missing_ok=True)
            for base in (self.s.uploads_path, self.s.outputs_path, self.s.extractions_path):
                shutil.rmtree(base / cid, ignore_errors=True)
        return existed

    # ------------------------------------------------------------ documents
    def document_path(self, cid: str, document_id: str) -> Path:
        return self.s.uploads_path / check_id(cid) / f"{check_id(document_id, 'document id')}.pdf"

    def add_document(self, cid: str, doc: dict) -> None:
        with self._lock:
            conv = self.get_conversation(cid)
            if conv is None:
                raise StorageError("Conversation not found")
            conv["documents"].append(doc)
            self.save_conversation(conv)

    def get_document(self, cid: str, document_id: str) -> Optional[dict]:
        conv = self.get_conversation(cid)
        if not conv:
            return None
        return next((d for d in conv["documents"] if d["id"] == document_id), None)

    # ------------------------------------------------------------ extractions
    def _ext_file(self, cid: str, eid: str) -> Path:
        return self.s.extractions_path / check_id(cid) / f"{check_id(eid, 'extraction id')}.json"

    def save_extraction(self, ext: Extraction) -> None:
        self._write_json(self._ext_file(ext.conversation_id, ext.extraction_id), ext.model_dump(mode="json"))

    def load_extraction(self, cid: str, eid: str) -> Optional[Extraction]:
        f = self._ext_file(cid, eid)
        if not f.exists():
            return None
        return Extraction.model_validate_json(f.read_text(encoding="utf-8"))

    def list_extractions(self, cid: str) -> list[Extraction]:
        d = self.s.extractions_path / check_id(cid)
        out = []
        if d.exists():
            for f in sorted(d.glob("*.json"), key=lambda x: x.stat().st_mtime):
                try:
                    out.append(Extraction.model_validate_json(f.read_text(encoding="utf-8")))
                except Exception:
                    continue
        return out

    # ------------------------------------------------------------ outputs
    def output_dir(self, cid: str) -> Path:
        d = self.s.outputs_path / check_id(cid)
        d.mkdir(parents=True, exist_ok=True)
        return d

    def find_output(self, cid: str, file_id: str) -> Optional[tuple[Path, str]]:
        """Resolve a generated file by id, searching only this conversation's extractions."""
        check_id(file_id, "file id")
        d = self.s.extractions_path / check_id(cid)
        if not d.exists():
            return None
        for f in d.glob("*.json"):
            try:
                ext = Extraction.model_validate_json(f.read_text(encoding="utf-8"))
            except Exception:
                continue
            for o in ext.outputs:
                if o.file_id == file_id and Path(o.path).exists():
                    return Path(o.path), o.filename
        return None

    # ------------------------------------------------------------ retention
    def cleanup(self) -> int:
        """Delete conversations (and their files) untouched for retention_days."""
        cutoff = time.time() - self.s.retention_days * 86400
        removed = 0
        for f in list(self.s.conversations_path.glob("*.json")):
            if f.stat().st_mtime < cutoff:
                self.delete_conversation(f.stem)
                removed += 1
        return removed

    def _write_json(self, path: Path, data: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        with self._lock:
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            tmp.replace(path)
