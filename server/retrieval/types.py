"""契约③的 Python 类型；不依赖 Agent 或 HTTP 层。"""

from dataclasses import asdict, dataclass, field
from typing import TypedDict


class RetrievalError(RuntimeError):
    def __init__(self, code: str, message: str, retryable: bool = False):
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable


class SearchHit(TypedDict):
    text: str
    chunk_id: str
    doc_id: str
    heading: str
    title: str
    source_url: str
    section_path: str
    score: float
    domain: str
    department: str
    category: str
    source_type: str
    published_at: str | None
    fetched_at: str | None
    access_required: bool


@dataclass
class IngestReport:
    document_count: int
    input_chunk_count: int
    chunk_count: int = 0
    succeeded: int = 0
    skipped: int = 0
    failed: int = 0
    failures: list[dict] = field(default_factory=list)
    chunking: dict = field(default_factory=dict)
    embedding_model: str = "BAAI/bge-m3"
    ingested_at: str = ""
    retired_doc_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)
