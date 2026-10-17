"""Knowledge-base loading + chunking. Each KB file = YAML front matter + Markdown body."""
import hashlib
import re
from pathlib import Path

import yaml

MAX_CHARS = 900
OVERLAP = 150   # max overlap, filled with whole sentences only


def load_doc(path: Path) -> tuple[dict, str]:
    raw = path.read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", raw, re.S)
    if not m:
        return {"doc_id": path.stem, "title": path.stem}, raw
    return yaml.safe_load(m.group(1)) or {}, m.group(2)


def _split_long(text: str):
    if len(text) <= MAX_CHARS:
        return [text]
    sents = re.split(r"(?<=[.!?])\s+", text)
    out, cur = [], []
    for s in sents:
        if cur and len(" ".join(cur + [s])) > MAX_CHARS:
            out.append(" ".join(cur))
            # overlap = trailing WHOLE sentences up to OVERLAP chars (never cuts a word or sentence in half)
            keep = []
            for prev in reversed(cur):
                if len(" ".join([prev] + keep)) > OVERLAP:
                    break
                keep.insert(0, prev)
            cur = keep
        cur.append(s)
    if cur:
        out.append(" ".join(cur))
    return [c.strip() for c in out]


def chunk(meta: dict, body: str) -> list[dict]:
    """Section-aware chunks: split on ## headings, then by sentences up to MAX_CHARS.
    The section heading + doc title are prefixed to the embedded text (helps retrieval)."""
    sections, title, cur_h, buf = [], meta.get("title", ""), "Overview", []
    for line in body.splitlines():
        if line.startswith("# "):
            continue
        if line.startswith(">"):  # editorial notes (e.g. 'paraphrased summary') are not content
            continue
        if line.startswith("## ") or line.startswith("### "):
            if "".join(buf).strip():
                sections.append((cur_h, "\n".join(buf).strip()))
            cur_h, buf = line.lstrip("# ").strip(), []
        else:
            buf.append(line)
    if "".join(buf).strip():
        sections.append((cur_h, "\n".join(buf).strip()))

    chunks = []
    for h, text in sections:
        for piece in _split_long(re.sub(r"\n{2,}", "\n", text)):
            i = len(chunks)
            cid = f"{meta.get('doc_id')}::{i:03d}"
            chunks.append({
                "id": cid,
                "document": f"{title} - {h}\n{piece}",
                "metadata": {
                    "doc_id": str(meta.get("doc_id")), "title": str(title), "publisher": str(meta.get("publisher", "")),
                    "source_url": str(meta.get("source_url", "")), "topic": str(meta.get("topic", "")),
                    "species": str(meta.get("species", "cat")), "updated": str(meta.get("updated", "unknown")),
                    "content_type": str(meta.get("content_type", "full_text")), "section": h, "chunk_index": i,
                    "sha1": hashlib.sha1(piece.encode()).hexdigest()[:12],
                },
            })
    return chunks


def load_all(kb_dir: str) -> list[dict]:
    out, seen = [], set()
    for p in sorted(Path(kb_dir).glob("*.md")):
        meta, body = load_doc(p)
        for c in chunk(meta, body):
            if c["metadata"]["sha1"] in seen:   # drop exact duplicate passages across sources
                continue
            seen.add(c["metadata"]["sha1"])
            out.append(c)
    return out


def snapshot_id(directory: str, pattern: str = "*.md", prefix: str = "kb") -> dict:
    """Content-addressed dataset version: sha256 over (relative path, file sha256) of every file.
    Same files -> same id on every machine; any edit/add/remove -> new id."""
    root = Path(directory)
    files = sorted(p for p in root.rglob(pattern)
                   if p.is_file() and not any(part.startswith(".") for part in p.relative_to(root).parts))
    h = hashlib.sha256()
    total = 0
    for p in files:
        data = p.read_bytes()
        total += len(data)
        h.update(str(p.relative_to(root)).encode())
        h.update(hashlib.sha256(data).digest())
    return {"snapshot_id": f"{prefix}-{h.hexdigest()[:12]}", "files": len(files), "bytes": total}
