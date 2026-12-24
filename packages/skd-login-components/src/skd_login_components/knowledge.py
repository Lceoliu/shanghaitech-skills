"""Chunk only user-selected course material, with precise file and page references."""

from __future__ import annotations

import json
from pathlib import Path
from zipfile import ZipFile

from bs4 import BeautifulSoup
from lxml import etree

from .center import Entry, ingest

EXTENSIONS = {".txt", ".md", ".json", ".html", ".htm", ".srt", ".vtt", ".pdf", ".docx", ".pptx"}


def pages(path: Path):
    ext = path.suffix.lower()
    if ext == ".pdf":
        from pypdf import PdfReader

        for number, page in enumerate(PdfReader(path).pages, 1):
            yield number, page.extract_text()
    elif ext in {".docx", ".pptx"}:
        with ZipFile(path) as archive:
            names = ["word/document.xml"] if ext == ".docx" else sorted(
                (n for n in archive.namelist() if n.startswith("ppt/slides/slide") and n.endswith(".xml")),
                key=lambda n: int(Path(n).stem[5:]))
            for number, name in enumerate(names, 1):
                root = etree.fromstring(archive.read(name), parser=etree.XMLParser(resolve_entities=False))
                yield number, "\n".join("".join(p.itertext()) for p in root.iter("{*}p"))
    else:
        text = path.read_text(encoding="utf-8-sig")
        if ext in {".html", ".htm"}:
            text = BeautifulSoup(text, "html.parser").get_text("\n", strip=True)
        if ext == ".json":
            obj = json.loads(text)
            if isinstance(obj, dict) and isinstance(obj.get("transcript"), dict):
                tr = obj["transcript"]
                text = tr.get("markdown") or tr.get("text") or tr.get("abstract") or text
        yield 1, text


def index(db, folder: Path, course: str, *, notify=False):
    root = folder.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Provide a dedicated course folder")
    scope = json.dumps([str(root), course], ensure_ascii=False)
    known = {}
    for row in db.execute("SELECT * FROM records WHERE source='local' AND scope=?", (scope,)):
        known.setdefault(row["url"], []).append(row)
    entries, empty = [], []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in EXTENSIONS or not path.resolve().is_relative_to(root):
            continue
        rel = path.relative_to(root)
        if any(part.startswith(".") for part in rel.parts):
            continue
        stat = path.stat()
        version = [stat.st_size, stat.st_mtime_ns]
        address = path.as_uri()
        cached = known.get(address)
        if cached and json.loads(cached[0]["details"])["version"] == version:
            entries.extend(Entry(r["remote"], "document", r["title"], r["body"], course, url=address,
                                 details=json.loads(r["details"])) for r in cached)
            continue
        start = len(entries)
        for page, content in pages(path):
            for offset in range(0, len(content), 1600):
                chunk = content[offset:offset + 1800].strip()
                if chunk:
                    entries.append(Entry(f"{rel}:{page}:{offset}", "document", str(rel), chunk, course,
                                         url=address, details=dict(page=page, offset=offset, version=version)))
        if len(entries) == start:
            empty.append(str(rel))
    result = ingest(db, "local", scope, entries, notify=notify, replace=True)
    return dict(result, folder=str(root), empty=empty)
