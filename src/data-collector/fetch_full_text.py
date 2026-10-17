"""COLLECT_MODE=full_text: fetch each source page's full text instead of using the curated summaries.

The curated files in knowledge_base/docs are paraphrased summaries (safe to keep in a repo). Fetch full text
only where each publisher's terms allow it (VCA/LifeLearn content is marked no-redistribution), keep it
local, and never commit it:

    docker compose run --rm -e COLLECT_MODE=full_text data-collector
"""
import re
from pathlib import Path

import trafilatura


def fetch(rows: list[dict], out: Path) -> None:
    for row in rows:
        html = trafilatura.fetch_url(row["source_url"])
        text = trafilatura.extract(html, output_format="markdown", include_links=False, include_tables=True) if html else None
        if not text:
            print("FAILED", row["doc_id"])
            continue
        text = re.sub(r"^#\s", "## ", text, flags=re.M)
        fm = "\n".join(f"{k}: {row[k]}" for k in ["doc_id", "title", "publisher", "source_url", "topic", "species", "updated"])
        (out / f"{row['doc_id']}.md").write_text(f"---\n{fm}\ncontent_type: full_text\n---\n# {row['title']}\n\n{text}\n")
        print("ok", row["doc_id"], len(text.split()), "words")
