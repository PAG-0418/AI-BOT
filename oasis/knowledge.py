import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class Chunk:
    id: str
    document_id: str
    language: str
    title: str
    content: str
    source: str
    checksum: str


def clean(text):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text)).strip()


def semantic_parts(text):
    """Keep short approved facts intact; split long material at paragraph boundaries.
    Never cut a long rule in the middle merely to meet a character budget.
    Content-derived anchors keep unchanged paragraphs stable across insertions.
    """
    if len(clean(text))<=1800:return [('0',clean(text))]
    parts=[];seen=set()
    for paragraph in re.split(r'\n\s*\n',text):
        value=clean(paragraph)
        if not value:continue
        if len(value)>1800:raise ValueError('Oversized paragraph needs editorial split with its qualifications')
        anchor=hashlib.sha256(value.encode()).hexdigest()[:16]
        if anchor not in seen:parts.append((anchor,value));seen.add(anchor)
    return parts


def load_knowledge(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    if not re.fullmatch(r'oasis-of-comfort-v1(?:-r[a-f0-9]{16})?',data['collection']):
        raise ValueError("Wrong collection")
    chunks = []
    seen = set()
    for doc in data["documents"]:
        if doc["id"] in seen or not re.fullmatch(r"[a-z][a-z0-9-]+", doc["id"]):
            raise ValueError("Duplicate/invalid document id")
        seen.add(doc["id"])
        if doc.get('archived',False):
            continue
        for lang in ("en", "ro", "ru"):
            # Curated paragraphs are semantic chunks. Never split an age/rate rule
            # from its qualification; oversized paragraphs require editorial review.
            raw=doc['text'][lang]
            if not raw.strip() or len(raw)>16000:raise ValueError('Document must be 1..16000 characters')
            title = clean(doc["title"][lang])
            if not title or len(title)>200:raise ValueError('Bounded title required')
            for anchor,content in semantic_parts(raw):
                digest = hashlib.sha256((title + "\n" + content + "\n" + doc["source"]).encode()).hexdigest()
                chunks.append(Chunk(f"{doc['id']}:{lang}:{anchor}", doc["id"], lang, title,
                                    content, doc["source"], digest))
    return data, chunks
