"""Settings, kept in one file on this computer. Nothing here is sent anywhere."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
import threading

APP = "Copyist"

DEFAULT_PROMPT = """You are transcribing a photograph or scan of a document for a researcher.

Transcribe all the text you can see, exactly as written:
- Keep the original language, spelling, punctuation and capitalisation. Do not translate, modernise, correct or summarise.
- Keep line breaks inside verse, addresses, lists and tables; join ordinary prose lines into paragraphs, with a blank line between paragraphs.
- Use Markdown only where the page itself has the structure: # for headings, - for lists, | tables | for tables.
- Never guess or invent text. Write [illegible] for text you cannot read and [?word?] for a reading you are unsure of.
- Use square brackets only for things that are not running text, for example [stamp: RECEIVED 3 MAY] or [handwritten note in margin: ...]. Do not describe the photograph, and do not label headings or paragraphs.
- If the page is blank, reply with [blank page].

Reply with the transcription only: no introduction, no commentary, no code fences."""

DRAFT_HINT = """A machine OCR draft of this page follows. It may contain errors, merged columns or missing text; use it only as a hint and trust the image.

<ocr_draft>
{draft}
</ocr_draft>"""

PRESETS = [
    {"id": "none", "label": "No model (Tesseract only)", "provider": "none"},
    {"id": "anthropic", "label": "Claude (Anthropic)", "provider": "anthropic", "base_url": "",
     "model": "claude-opus-5-5", "key_env": "ANTHROPIC_API_KEY"},
    {"id": "openai", "label": "OpenAI", "provider": "openai", "base_url": "https://api.openai.com/v1",
     "key_env": "OPENAI_API_KEY"},
    {"id": "gemini", "label": "Google Gemini", "provider": "openai",
     "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/", "key_env": "GEMINI_API_KEY"},
    {"id": "openrouter", "label": "OpenRouter", "provider": "openai", "base_url": "https://openrouter.ai/api/v1",
     "key_env": "OPENROUTER_API_KEY"},
    {"id": "deepseek", "label": "DeepSeek", "provider": "openai", "base_url": "https://api.deepseek.com/v1",
     "key_env": "DEEPSEEK_API_KEY"},
    {"id": "qwen", "label": "Qwen (Alibaba Cloud)", "provider": "openai",
     "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "key_env": "DASHSCOPE_API_KEY"},
    {"id": "ollama", "label": "Ollama (on this computer)", "provider": "openai",
     "base_url": "http://localhost:11434/v1", "local": True},
    {"id": "lmstudio", "label": "LM Studio (on this computer)", "provider": "openai",
     "base_url": "http://localhost:1234/v1", "local": True},
    {"id": "custom", "label": "Other OpenAI-compatible service", "provider": "openai", "base_url": ""},
]

DEFAULTS = {
    "preset": "none",
    "provider": "none",          # none | anthropic | openai
    "base_url": "",
    "api_key": "",
    "model": "",
    "effort": "medium",          # Claude only: low | medium | high | xhigh | max
    "reasoning": "auto",         # other services: auto | service | none | low | medium | high
    "mode": "both",              # tesseract | model | both
    "languages": ["eng"],
    "max_image_side": 2000,
    "workers": 2,
    "timeout": 600,
    "prompt": "",                # empty means DEFAULT_PROMPT
    "reference_patterns": "",    # extra archive-reference regular expressions, one per line
    "detect_page_numbers": True,  # look for printed page numbers in the margins
    "recent": [],                # [{"source": ..., "output": ...}]
    "ui_language": "auto",       # auto | en | zh
}
MODES = ("tesseract", "model", "both")
EFFORTS = ("low", "medium", "high", "xhigh", "max")
REASONING = ("auto", "service", "none", "low", "medium", "high")


def config_dir() -> Path:
    override = os.environ.get("COPYIST_CONFIG_DIR")
    if override:
        return Path(override).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP
    if os.name == "nt":
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / APP
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "copyist"


def preset(preset_id):
    return next((p for p in PRESETS if p["id"] == preset_id), None)


def write_private(path: Path, text: str):
    """Write atomically; the settings file holds an API key, so only the owner may read it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=path.suffix)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.chmod(temp, 0o600)
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


class Settings:
    def __init__(self, directory: Path | None = None):
        self.path = Path(directory or config_dir()) / "settings.json"
        self.lock = threading.Lock()
        self.data = dict(DEFAULTS)
        if self.path.is_file():
            try:
                saved = json.loads(self.path.read_text(encoding="utf-8"))
                self.data.update({k: v for k, v in saved.items() if k in DEFAULTS})
            except (OSError, ValueError):
                pass

    def get(self, key):
        return self.data.get(key, DEFAULTS.get(key))

    def update(self, changes: dict):
        with self.lock:
            clean = validate(changes, self.data)
            self.data.update(clean)
            write_private(self.path, json.dumps(self.data, ensure_ascii=False, indent=2))
            return dict(self.data)

    def api_key(self):
        """The saved key, or the provider's usual environment variable."""
        if self.data.get("api_key"):
            return self.data["api_key"]
        p = preset(self.data.get("preset")) or {}
        return os.environ.get(p.get("key_env") or "", "")

    def prompt(self):
        return self.data.get("prompt") or DEFAULT_PROMPT

    def public(self):
        """Settings for the browser: the key itself is never sent back, only whether one is set."""
        out = {k: v for k, v in self.data.items() if k != "api_key"}
        p = preset(self.data.get("preset")) or {}
        out["api_key_set"] = bool(self.data.get("api_key"))
        out["api_key_from_env"] = bool(not self.data.get("api_key") and p.get("key_env") and os.environ.get(p["key_env"]))
        out["key_env"] = p.get("key_env")
        out["default_prompt"] = DEFAULT_PROMPT
        return out

    def remember(self, source: str, output: str):
        with self.lock:
            recent = [r for r in self.data.get("recent", []) if r.get("source") != source]
            self.data["recent"] = [{"source": source, "output": output}] + recent[:19]
            write_private(self.path, json.dumps(self.data, ensure_ascii=False, indent=2))

    def forget(self, source: str):
        with self.lock:
            self.data["recent"] = [r for r in self.data.get("recent", []) if r.get("source") != source]
            write_private(self.path, json.dumps(self.data, ensure_ascii=False, indent=2))


def validate(changes: dict, current: dict) -> dict:
    out = {}
    for key, value in (changes or {}).items():
        if key not in DEFAULTS or key == "recent":
            continue
        if key == "preset":
            p = preset(value)
            if not p:
                raise ValueError("Unknown provider")
            out["preset"] = value
            out["provider"] = p["provider"]
            if "base_url" not in changes:
                out["base_url"] = p.get("base_url", "")
            if "model" not in changes and value != current.get("preset"):
                out["model"] = p.get("model", "")
        elif key == "provider":
            continue  # follows the preset
        elif key == "mode":
            if value not in MODES:
                raise ValueError("Unknown mode")
            out[key] = value
        elif key == "reasoning":
            if value not in REASONING:
                raise ValueError("Unknown thinking setting")
            out[key] = value
        elif key == "effort":
            if value not in EFFORTS:
                raise ValueError("Unknown effort")
            out[key] = value
        elif key == "languages":
            if not isinstance(value, list) or not value or not all(isinstance(v, str) and v.replace("_", "").isalnum() for v in value):
                raise ValueError("Choose at least one OCR language")
            out[key] = value
        elif key in ("max_image_side", "workers", "timeout"):
            number = int(value)
            limits = {"max_image_side": (512, 8000), "workers": (1, 8), "timeout": (30, 3600)}[key]
            out[key] = max(limits[0], min(limits[1], number))
        elif key == "detect_page_numbers":
            out[key] = bool(value)
        elif key == "ui_language":
            if value not in ("auto", "en", "zh"):
                raise ValueError("Unknown language")
            out[key] = value
        elif key == "reference_patterns":
            from .references import compile_custom
            compile_custom(str(value or ""))  # raises ValueError naming the bad line
            out[key] = str(value or "")
        elif key == "api_key":
            if value is None:
                continue  # unchanged
            out[key] = str(value).strip()
        else:
            out[key] = str(value or "").strip() if key != "prompt" else str(value or "")
    return out
