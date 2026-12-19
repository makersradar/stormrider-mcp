"""Stormrider voice output with ZONOS3 Mini on the CPU: a natural local voice for PCs without an NVIDIA GPU.

Installed by `stormrider setup --tts zonos` into %LOCALAPPDATA%\\stormrider-mcp\\tts-zonos:
  - llama.cpp's llama-server, the official CPU build for Windows (ggml-org, MIT), pinned and checked by SHA-256
  - ZONOS3 Mini (Zyphra, Apache-2.0) as GGUF from ggml-org on Hugging Face, pinned and checked by SHA-256
Nothing is bundled with Stormrider; both are downloaded from their original sources under their licenses.

At run time llama-server loads the model once (~1 s) and listens on 127.0.0.1 with a random port and a random
API key. Each sentence is streamed back as 16-bit PCM and played while it is still being generated.
Measured on a 16-core desktop CPU: ~4x faster than real time (2.9x with 4 threads), ~2.1 GB RAM, no GPU.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import List, Optional

LLAMA_BUILD = "b13409"
LLAMA_ZIP = {
    "name": f"llama-{LLAMA_BUILD}-bin-win-cpu-x64.zip",
    "url": f"https://github.com/ggml-org/llama.cpp/releases/download/{LLAMA_BUILD}/llama-{LLAMA_BUILD}-bin-win-cpu-x64.zip",
    "size": 27546324,
    "sha256": "ad24386308a83f5c28ecb31343afad4c801374958711b6633c139774f0dee8db",
}
HF_REPO, HF_REV = "ggml-org/ZONOS3-Mini-GGUF", "932e429e3c75b5eda8325bf9c21f6c3d2b3059e2"
MODEL_FILES = [
    {"name": "ZONOS3-Mini-Q8_0.gguf", "size": 854726208,
     "sha256": "60568efc88e2f9231f4f5c061e246421f575986642d72ab9ae68f77d6cf76be4"},
    {"name": "mmproj-ZONOS3-Mini-F32.gguf", "size": 1142502880,
     "sha256": "aeeb92325b4b6927bef656390b78e1246148065f947d8b59c2663557a809414d"},
]
for _f in MODEL_FILES:
    _f["url"] = f"https://huggingface.co/{HF_REPO}/resolve/{HF_REV}/{_f['name']}"

LICENSE_NOTE = (
    "ZONOS3 Mini is Zyphra's text-to-speech model, weights licensed Apache-2.0\n"
    "(https://huggingface.co/Zyphra/ZONOS3-Mini), converted to GGUF by ggml-org. It runs with llama.cpp\n"
    "(MIT, https://github.com/ggml-org/llama.cpp). Both are downloaded from their sources to this PC;\n"
    "Stormrider (MIT) does not bundle or redistribute them."
)
# Predefined voices of the release, by language (see `GET /props` -> voices). Others: pass --voice <name>.
DEFAULT_VOICE = {"de": "Wolfgang", "en": "Savannah", "fr": "Gaspard", "it": "Ginevra", "es": "Ximena", "pt": "Leonor",
                 "hi": "Ananya", "ko": "Seoyeon", "zh": "Meilin", "te": "Sravya"}


def env_dir() -> Path:
    if os.environ.get("STORMRIDER_TTS_ZONOS_DIR"):
        return Path(os.environ["STORMRIDER_TTS_ZONOS_DIR"])
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    return Path(base) / "stormrider-mcp" / "tts-zonos"


def server_exe(root: Optional[Path] = None) -> Path:
    return (root or env_dir()) / "bin" / "llama-server.exe"


def model_path(name: str, root: Optional[Path] = None) -> Path:
    return (root or env_dir()) / "model" / name


def installed(root: Optional[Path] = None) -> bool:
    """The server and both model files are there with the expected sizes (hashes were checked at download)."""
    if not server_exe(root).is_file():
        return False
    for f in MODEL_FILES:
        p = model_path(f["name"], root)
        if not p.is_file() or p.stat().st_size != f["size"]:
            return False
    return True


def resolve_voice(want: Optional[str], voices: List[str], language: Optional[str]) -> Optional[str]:
    """Map 'liesel', 'Liesel_de_F_1' or nothing (-> a default voice for the language) to a voice id of the model."""
    if not voices:
        return None
    if want:
        w = want.strip().lower()
        for v in voices:
            if v.lower() == w:
                return v
        for v in voices:
            if v.lower().split("_")[0] == w or v.lower().startswith(w):
                return v
        return None
    lang = (language or "").lower()[:2]
    name = DEFAULT_VOICE.get(lang)
    if name:
        for v in voices:
            if v.split("_")[0] == name:
                return v
    if lang:
        for v in voices:
            if re.search(rf"_{re.escape(lang)}[-_]", v.lower()):
                return v
    return None


def pcm_format(content_type: str) -> tuple:
    """'audio/pcm;rate=44100;encoding=signed-int;bits=16' -> (44100, 1)."""
    rate = re.search(r"rate=(\d+)", content_type or "")
    ch = re.search(r"channels=(\d+)", content_type or "")
    return (int(rate.group(1)) if rate else 44100), (int(ch.group(1)) if ch else 1)


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class ZonosSpeaker:
    """Starts llama-server at once (loading takes ~1 s); the first say() waits until it answers /health."""

    name = "zonos3"

    def __init__(self, language: Optional[str], voice: Optional[str] = None, root: Optional[Path] = None):
        self.language = (language or "").lower()[:2] or None
        self.want_voice, self.voice, self.ready, self.info = voice, None, False, {}
        self.port, self.key = _free_port(), secrets.token_urlsafe(24)
        root = root or env_dir()
        log = Path(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()) / "stormrider-mcp" / "tts-zonos.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        cmd = [str(server_exe(root)), "-m", str(model_path(MODEL_FILES[0]["name"], root)),
               "-mm", str(model_path(MODEL_FILES[1]["name"], root)),
               "--host", "127.0.0.1", "--port", str(self.port), "--no-webui"]
        if self.language:
            cmd += ["--tts-lang", self.language]
        if os.environ.get("STORMRIDER_TTS_THREADS"):
            cmd += ["-t", os.environ["STORMRIDER_TTS_THREADS"]]
        self.t0 = time.perf_counter()
        # The key goes through the environment, so it does not show up in the process list.
        self.proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=open(log, "w"), stderr=subprocess.STDOUT,
                                     env=dict(os.environ, LLAMA_API_KEY=self.key),
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        import reflex_proc
        reflex_proc.die_with_me(self.proc)  # also when the terminal window is closed

    def _request(self, path: str, body: Optional[dict] = None, timeout: float = 5.0):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}",
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"})
        return urllib.request.urlopen(req, timeout=timeout)

    def wait_ready(self, timeout_s: float = 90.0) -> bool:
        if self.ready:
            return True
        end = time.time() + timeout_s
        while time.time() < end and self.proc.poll() is None:
            try:
                with self._request("/health", timeout=2) as r:
                    if r.status == 200:
                        break
            except (urllib.error.URLError, OSError):
                pass
            time.sleep(0.2)
        else:
            return False
        try:
            with self._request("/props", timeout=5) as r:
                voices = json.loads(r.read()).get("voices") or []
        except Exception:
            voices = []
        self.voice = resolve_voice(self.want_voice, voices, self.language)
        if self.want_voice and not self.voice:
            print(f"[voice] zonos3 has no voice {self.want_voice!r}; voices: {', '.join(voices)}", flush=True)
        self.ready = True
        self.info = {"load_s": round(time.perf_counter() - self.t0, 1), "voice": self.voice}
        return True

    def _speak_once(self, text: str) -> dict:
        import sounddevice as sd
        body = {"input": text, "response_format": "pcm16", "stream": True}
        if self.language:
            body["lang"] = self.language
        if self.voice:
            body["voice"] = self.voice
        t = time.perf_counter()
        first, stream, rest = None, None, b""
        try:
            with self._request("/tts", body, timeout=120) as r:
                rate, channels = pcm_format(r.headers.get("Content-Type", ""))
                while True:
                    chunk = r.read(8192)
                    if not chunk:
                        break
                    data = rest + chunk
                    cut = len(data) - len(data) % (2 * channels)  # whole 16-bit frames only
                    data, rest = data[:cut], data[cut:]
                    if not data:
                        continue
                    if stream is None:
                        first = time.perf_counter() - t
                        stream = sd.RawOutputStream(samplerate=rate, channels=channels, dtype="int16")
                        stream.start()
                    stream.write(data)
            if stream is not None:
                time.sleep(0.15)  # let the device buffer drain
                stream.stop()
                stream.close()
            return {"ok": True, "first_ms": round(first * 1000) if first is not None else None,
                    "seconds": round(time.perf_counter() - t, 2)}
        except Exception as e:
            try:
                if stream is not None:
                    stream.abort()
                    stream.close()
            except Exception:
                pass
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}

    def say(self, text: str) -> bool:
        if not text or not self.wait_ready():
            return False
        for attempt in (1, 2):  # one retry: a failed audio device or a hiccup should not cost the voice
            res = self._speak_once(text)
            self.info["last"] = res
            if res.get("ok"):
                return True
            print(f"[voice] zonos3 failed ({res.get('error', '?')}){' - retrying' if attempt == 1 else ''}", flush=True)
            if self.proc.poll() is not None:
                break
        return False

    def close(self) -> None:
        try:
            self.proc.terminate()
            self.proc.wait(timeout=10)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass
