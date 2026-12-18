"""Read one document with a reader, check it, and cache the result by file hash."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Protocol

from .model import Extraction
from .validate import validate


class Reader(Protocol):
    name: str

    def read(self, pdf_bytes: bytes, filename: str) -> Extraction: ...


def file_digest(pdf_bytes: bytes) -> str:
    return hashlib.sha256(pdf_bytes).hexdigest()


class ExtractionCache:
    """One JSON file per (reader, PDF content). The same file is never read twice by the same reader."""

    def __init__(self, directory: Path):
        self.directory = Path(directory)

    def _path(self, reader_name: str, digest: str) -> Path:
        folder = re.sub(r"[^a-z0-9._-]+", "-", reader_name.lower())
        return self.directory / folder / f"{digest}.json"

    def get(self, reader_name: str, digest: str) -> Extraction | None:
        path = self._path(reader_name, digest)
        if not path.exists():
            return None
        return Extraction.from_dict(json.loads(path.read_text(encoding="utf-8")))

    def put(self, reader_name: str, digest: str, extraction: Extraction) -> None:
        path = self._path(reader_name, digest)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(extraction.to_dict(), indent=2), encoding="utf-8")


def read_document(pdf_bytes: bytes, filename: str, reader: Reader,
                  cache: ExtractionCache | None = None) -> Extraction:
    digest = file_digest(pdf_bytes)
    if cache is not None:
        cached = cache.get(reader.name, digest)
        if cached is not None:
            cached.file = filename
            cached.from_cache = True
            return cached
    extraction = validate(reader.read(pdf_bytes, filename))
    if cache is not None and not extraction.retry:
        cache.put(reader.name, digest, extraction)
    return extraction
