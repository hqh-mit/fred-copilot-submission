"""Ready-made phrase audio kept on disk, so a restart of fred-tts loads the common replies instead of making them again.

Hung asked for this on 4 Dec 2026: making the ~100 common phrases takes Piper most of a minute of CPU at every start,
and during that minute speech recognition shares the processor with it. With the store, only the first start (or a
change of voice or wording) makes them; later starts read about 6 MB of small WAV files.

Layout: <folder>/<voice key>/<text key>.wav
- The voice key changes when the voice file changes (name, size, modification time) or FORMAT changes, so audio from
  another voice is never played. Folders of older voice keys are removed when the store opens.
- The text key is a hash of the tidied text, so file names never contain reply text.
Standard library only. Any disk problem turns the store off with one log line; the service then works as before.
"""

from __future__ import annotations

import hashlib
import io
import logging
import os
import re
import shutil
import wave
from pathlib import Path

log = logging.getLogger("fred-tts")

FORMAT = 1                              # bump when the stored audio would differ for the same voice and text
_KEY = re.compile(r"^[0-9a-f]{16}$")    # only folders that look like our voice keys are ever removed


def voice_key(voice_path: Path) -> str:
    """16 hex characters naming one voice file as it is now (and its .onnx.json)."""
    h = hashlib.sha256(f"fred-tts-store {FORMAT}".encode())
    for p in (voice_path, Path(f"{voice_path}.json")):
        st = p.stat()
        h.update(f"|{p.name}|{st.st_size}|{st.st_mtime_ns}".encode())
    return h.hexdigest()[:16]


def text_key(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]


def plays(data: bytes) -> bool:
    """True if `data` is a readable WAV file with at least one frame."""
    try:
        with wave.open(io.BytesIO(data)) as w:
            return w.getnframes() > 0
    except (wave.Error, EOFError):
        return False


class PhraseStore:
    def __init__(self, folder: Path, key: str):
        self.dir = Path(folder) / key
        self.ok = True
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            for other in Path(folder).iterdir():   # audio from older voices or formats: never played again
                if other.is_dir() and other.name != key and _KEY.match(other.name):
                    shutil.rmtree(other, ignore_errors=True)
        except OSError as e:
            self._off(e)

    def _off(self, e: OSError) -> None:
        if self.ok:
            log.warning("phrase store off (%s: %s); phrases are made at each start instead", type(e).__name__,
                        e.strerror or "")
        self.ok = False

    def _path(self, text: str) -> Path:
        return self.dir / f"{text_key(text)}.wav"

    def load(self, text: str) -> bytes | None:
        """The stored audio for `text`, or None. A damaged file is deleted, so it gets made again."""
        if not self.ok:
            return None
        p = self._path(text)
        try:
            data = p.read_bytes()
        except FileNotFoundError:
            return None
        except OSError as e:
            self._off(e)
            return None
        if plays(data):
            return data
        p.unlink(missing_ok=True)
        return None

    def save(self, text: str, data: bytes) -> None:
        """Keep `data` for `text`. Written to a temporary name first, so a crash never leaves half a file."""
        if not self.ok:
            return
        p = self._path(text)
        tmp = p.with_suffix(f".tmp{os.getpid()}")
        try:
            tmp.write_bytes(data)
            os.replace(tmp, p)
        except OSError as e:
            tmp.unlink(missing_ok=True)
            self._off(e)
