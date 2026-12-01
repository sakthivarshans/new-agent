"""PaddleOCR wrapper. The model is created ONCE at service start-up and reused."""
from __future__ import annotations

import json
import logging
from typing import Any, Protocol

import numpy as np

from .schemas import OcrElement

log = logging.getLogger("ocr.engine")


class OcrEngine(Protocol):
    name: str
    version: str
    layout_supported: bool

    def load(self) -> None: ...
    def recognize(self, image_rgb: np.ndarray) -> list[OcrElement]: ...


def _to_list(v: Any) -> Any:
    return v.tolist() if hasattr(v, "tolist") else v


def polygon_to_bbox(poly: list[list[float]]) -> list[float]:
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    return [round(min(xs), 1), round(min(ys), 1), round(max(xs), 1), round(max(ys), 1)]


def default_config(major: int) -> dict:
    if major >= 3:
        # PP-OCRv5 pipeline. Orientation/unwarping off: PDF pages rendered by PyMuPDF are upright.
        return {
            "use_doc_orientation_classify": False,
            "use_doc_unwarping": False,
            "use_textline_orientation": False,
        }
    return {"use_angle_cls": True, "lang": "en", "show_log": False}


class PaddleOcrEngine:
    name = "PaddleOCR"
    layout_supported = False

    def __init__(self, config_json: str = ""):
        self.config_json = config_json
        self.version = "unloaded"
        self.major = 3
        self._ocr = None
        self.config: dict = {}

    def load(self) -> None:
        import paddleocr  # lazy: lets the service be imported/tested without Paddle installed
        from paddleocr import PaddleOCR

        self.version = str(getattr(paddleocr, "__version__", "unknown"))
        try:
            self.major = int(self.version.split(".")[0])
        except ValueError:
            self.major = 3
        cfg = json.loads(self.config_json) if self.config_json.strip() else default_config(self.major)
        self.config = cfg
        log.info("Loading PaddleOCR %s with config %s", self.version, cfg)
        self._ocr = PaddleOCR(**cfg)
        log.info("PaddleOCR loaded")

    def recognize(self, image_rgb: np.ndarray) -> list[OcrElement]:
        if self._ocr is None:
            raise RuntimeError("PaddleOCR model is not loaded")
        bgr = np.ascontiguousarray(image_rgb[:, :, ::-1])  # Paddle expects BGR ndarrays
        if self.major >= 3:
            return self._parse_v3(self._ocr.predict(bgr))
        return self._parse_v2(self._ocr.ocr(bgr, cls=bool(self.config.get("use_angle_cls", True))))

    @staticmethod
    def _parse_v3(results: Any) -> list[OcrElement]:
        out: list[OcrElement] = []
        for r in results or []:
            if isinstance(r, dict):
                data = r.get("res", r)
            elif hasattr(r, "json"):
                j = r.json
                data = j.get("res", j) if isinstance(j, dict) else j
            else:
                data = getattr(r, "res", {})
            texts = _to_list(data.get("rec_texts", [])) or []
            scores = _to_list(data.get("rec_scores", [])) or []
            polys = _to_list(data.get("rec_polys", None))
            if polys is None or len(polys) == 0:
                polys = _to_list(data.get("dt_polys", [])) or []
            for i, text in enumerate(texts):
                if not str(text).strip() or i >= len(polys):
                    continue
                poly = [[float(x), float(y)] for x, y in polys[i]]
                out.append(OcrElement(
                    text=str(text), bbox=polygon_to_bbox(poly), polygon=poly,
                    confidence=float(min(max(scores[i], 0.0), 1.0)) if i < len(scores) else 0.0,
                ))
        return out

    @staticmethod
    def _parse_v2(results: Any) -> list[OcrElement]:
        out: list[OcrElement] = []
        for page in results or []:
            for line in page or []:
                poly = [[float(x), float(y)] for x, y in line[0]]
                text, score = line[1]
                if not str(text).strip():
                    continue
                out.append(OcrElement(
                    text=str(text), bbox=polygon_to_bbox(poly), polygon=poly,
                    confidence=float(min(max(score, 0.0), 1.0)),
                ))
        return out
