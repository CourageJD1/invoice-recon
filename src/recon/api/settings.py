"""Settings, read from the environment or a .env file.

DATABASE_URL       PostgreSQL connection string (required)
RECON_API_TOKEN    token for every change (uploads, matching, corrections). Without
                   it the service is read-only: safe for a public demo.
RECON_READER       "rules" (default, free) or "claude" (uses the Claude API per upload)
RECON_CLAUDE_MODEL Claude model for the claude reader (default claude-haiku-5-5)
RECON_DEMO_BATCH   name of a demo batch to load at startup if the database lacks it
                   (batch A's synthetic content), e.g. "A". Unset: no demo data.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from recon.db.connection import database_url, setting

READERS = ("rules", "claude")


@dataclass(frozen=True)
class Settings:
    database_url: str | None = None
    api_token: str | None = None
    reader_name: str = "rules"
    claude_model: str | None = None
    demo_batch: str | None = None
    cache_dir: Path = Path("data") / "cache"

    @classmethod
    def from_env(cls) -> Settings:
        reader = (setting("RECON_READER") or "rules").lower()
        if reader not in READERS:
            raise ValueError(f"RECON_READER must be one of {', '.join(READERS)}, not {reader!r}")
        return cls(
            database_url=database_url(),
            api_token=setting("RECON_API_TOKEN"),
            reader_name=reader,
            claude_model=setting("RECON_CLAUDE_MODEL"),
            demo_batch=setting("RECON_DEMO_BATCH"),
        )

    def reader(self):
        if self.reader_name == "claude":
            from recon.extract.claude import ClaudeReader

            return ClaudeReader(model=self.claude_model)
        from recon.extract.rules import RulesReader

        return RulesReader()

    def cache(self):
        if self.reader_name != "claude":
            return None
        from recon.extract.pipeline import ExtractionCache

        return ExtractionCache(self.cache_dir)
