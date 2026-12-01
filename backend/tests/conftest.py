import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # backend/
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "paddleocr-service"))  # for TextLayerEngine only

from app.config import Settings  # noqa: E402
from app.services.storage import Storage  # noqa: E402
from tests.helpers import make_pdf  # noqa: E402


@pytest.fixture()
def settings(tmp_path):
    return Settings(openrouter_api_key="test-key", data_directory=str(tmp_path / "data"),
                    upload_directory=str(tmp_path / "data/uploads"), output_directory=str(tmp_path / "data/outputs"),
                    ocr_poll_interval=0.01, _env_file=None)


@pytest.fixture()
def storage(settings):
    return Storage(settings)


@pytest.fixture()
def sample_pdf(tmp_path):
    return make_pdf(tmp_path / "sample.pdf")


@pytest.fixture()
def conversation(storage, sample_pdf):
    """A conversation that already contains the sample PDF as an uploaded document."""
    import shutil
    from app.services.pdf_inspector import inspect_pdf
    conv = storage.create_conversation()
    doc_id = "doc_aaaaaaaaaaaa"
    dest = storage.document_path(conv["id"], doc_id)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(sample_pdf, dest)
    info = inspect_pdf(dest)
    storage.add_document(conv["id"], {"id": doc_id, "name": "sample.pdf", "size": info.size_bytes, "pages": info.page_count})
    return conv["id"], doc_id
