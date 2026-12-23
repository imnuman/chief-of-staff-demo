"""Voice notes to text with a local Whisper model. Audio never leaves the server."""

from __future__ import annotations

import asyncio
import logging
from functools import lru_cache
from pathlib import Path

log = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _model(size: str):  # type: ignore[no-untyped-def]
    from faster_whisper import WhisperModel

    log.info("loading whisper model %s", size)
    return WhisperModel(size, device="cpu", compute_type="int8")


def _transcribe_sync(path: Path, size: str) -> str:
    segments, _info = _model(size).transcribe(str(path), vad_filter=True)
    return " ".join(segment.text.strip() for segment in segments).strip()


async def transcribe(path: Path, size: str = "base") -> str:
    return await asyncio.to_thread(_transcribe_sync, path, size)
