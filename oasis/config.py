import json
import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COLLECTION = "oasis-of-comfort-v1"


@dataclass(frozen=True)
class Settings:
    dsn: str = field(repr=False)
    api_key: str = field(repr=False)
    collection: str = COLLECTION
    embedding_model: str = "bge-m3:latest"
    dimension: int = 1024
    llm_model: str = "qwen3:4b"
    ollama_url: str = "http://127.0.0.1:11434"
    timeout: float = 35.0
    top_k: int = 6
    min_similarity: float = 0.40
    kb_path: Path = ROOT / "knowledge/oasis/v1/documents.json"

    @classmethod
    def load(cls, indexer=False):
        path = Path(os.environ["OASIS_RAG_CONFIG"])
        value = json.loads(path.read_text(encoding="utf-8-sig"))
        # No .env auto-loading, Langfuse export or legacy DB fallback.
        dsn = value["indexer_dsn" if indexer else "runtime_dsn"]
        if not value.get("api_key") or len(value["api_key"]) < 32:
            raise ValueError("Private service key required")
        kb_path=ROOT/'knowledge/oasis/v1/documents.json'
        collection=json.loads(kb_path.read_text(encoding='utf-8'))['collection']
        import re
        if not re.fullmatch(r'oasis-of-comfort-v1(?:-r[a-f0-9]{16})?',collection):
            raise ValueError('Unexpected knowledge namespace')
        return cls(dsn=dsn, api_key=value["api_key"],collection=collection,
                   embedding_model=value.get("embedding_model", "bge-m3:latest"),
                   llm_model=value.get("llm_model", "qwen3:4b"))
