"""Send a page image to the model the user chose and get a transcription back.

Two connectors cover the common services:
- "anthropic": Claude, through the official Anthropic SDK.
- "openai": any OpenAI-compatible chat-completions service (OpenAI, Gemini,
  OpenRouter, DeepSeek, Qwen, and local servers such as Ollama or LM Studio),
  through the official OpenAI SDK with a custom base URL.

Images go only to the service the user configured. Nothing is logged here.
"""
from __future__ import annotations

import base64
import io
import re
import time

from .config import DRAFT_HINT

# Claude models that accept server-side refusal fallbacks ("default" routing).
CLAUDE_FALLBACK_MODELS = {"claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5"}
FALLBACK_BETA = "server-side-fallback-2026-07-01"
# Claude models that accept output_config.effort.
CLAUDE_EFFORT = re.compile(r"^claude-(fable|mythos|opus-5|opus-4-[5-8]|sonnet-5|sonnet-4-6|haiku-5)")
CLAUDE_MAX_TOKENS = 64000
# Other services: a cap keeps a model that starts repeating itself from running for many minutes.
OPENAI_MAX_TOKENS = 16000


class ModelError(RuntimeError):
    """A model call failed; the message is safe to show to the user."""


def configured(settings) -> bool:
    return settings.get("provider") in ("anthropic", "openai") and bool(settings.get("model"))


def _user_text(draft):
    text = "Transcribe this page."
    if draft and draft.strip():
        text += "\n\n" + DRAFT_HINT.format(draft=draft.strip()[:30000])
    return text


def clean(text: str) -> str:
    """Drop a code fence a model may wrap around the whole answer."""
    text = (text or "").strip()
    fence = re.fullmatch(r"```[a-zA-Z]*\n(.*)\n```", text, flags=re.S)
    return (fence.group(1) if fence else text).strip()


def transcribe(settings, jpeg: bytes, draft: str | None = None, *, prompt: str | None = None):
    """Returns {"text", "model", "provider", "elapsed_seconds", "usage", "truncated"}."""
    provider = settings.get("provider")
    if not configured(settings):
        raise ModelError("No model is set up. Choose one in Settings.")
    start = time.perf_counter()
    try:
        if provider == "anthropic":
            result = _anthropic(settings, jpeg, prompt or settings.prompt(), _user_text(draft))
        else:
            result = _openai(settings, jpeg, prompt or settings.prompt(), _user_text(draft))
    except ModelError:
        raise
    except Exception as exc:  # SDK errors become one readable sentence
        raise ModelError(friendly(exc)) from None
    result.update(provider=provider, elapsed_seconds=round(time.perf_counter() - start, 2),
                  text=clean(result["text"]))
    if not result["text"]:
        raise ModelError("The model returned no text.")
    return result


def _anthropic_client(settings):
    import anthropic
    kwargs = {"timeout": float(settings.get("timeout") or 600), "max_retries": 2}
    key = settings.api_key()
    if key:  # otherwise the SDK uses ANTHROPIC_API_KEY or an `ant auth login` sign-in
        kwargs["api_key"] = key
    if settings.get("base_url"):
        kwargs["base_url"] = settings.get("base_url")
    return anthropic.Anthropic(**kwargs)


def _anthropic(settings, jpeg, system, user_text):
    client = _anthropic_client(settings)
    model = settings.get("model")
    params = {
        "model": model,
        "max_tokens": CLAUDE_MAX_TOKENS,
        "system": system,
        "messages": [{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                         "data": base64.standard_b64encode(jpeg).decode("ascii")}},
            {"type": "text", "text": user_text},
        ]}],
    }
    if CLAUDE_EFFORT.match(model):
        params["output_config"] = {"effort": settings.get("effort") or "medium"}
    if model in CLAUDE_FALLBACK_MODELS:
        # On a policy decline, the API re-runs the request on Anthropic's recommended fallback model.
        stream = client.beta.messages.stream(**params, betas=[FALLBACK_BETA], fallbacks="default")
    else:
        stream = client.messages.stream(**params)
    with stream as s:
        message = s.get_final_message()
    if message.stop_reason == "refusal":
        raise ModelError("The model declined to transcribe this page.")
    text = "".join(block.text for block in message.content if block.type == "text")
    usage = getattr(message, "usage", None)
    return {"text": text, "model": message.model,
            "truncated": message.stop_reason == "max_tokens",
            "usage": {"input_tokens": getattr(usage, "input_tokens", None),
                      "output_tokens": getattr(usage, "output_tokens", None)}}


def _openai_client(settings):
    import openai
    base_url = settings.get("base_url")
    if not base_url:
        raise ModelError("Enter the service address (base URL) in Settings.")
    # Local servers ignore the key, but the SDK requires one.
    return openai.OpenAI(api_key=settings.api_key() or "not-needed", base_url=base_url,
                         timeout=float(settings.get("timeout") or 600), max_retries=2)


def _openai(settings, jpeg, system, user_text):
    client = _openai_client(settings)
    data_url = "data:image/jpeg;base64," + base64.standard_b64encode(jpeg).decode("ascii")
    # OpenAI's own reasoning models accept only max_completion_tokens; other services expect max_tokens.
    limit = ({"max_completion_tokens": OPENAI_MAX_TOKENS} if "api.openai.com" in (settings.get("base_url") or "")
             else {"max_tokens": OPENAI_MAX_TOKENS})
    effort = reasoning_effort(settings)
    if effort:
        limit["reasoning_effort"] = effort
    response = client.chat.completions.create(
        model=settings.get("model"), **limit,
        messages=[{"role": "system", "content": system},
                  {"role": "user", "content": [{"type": "text", "text": user_text},
                                               {"type": "image_url", "image_url": {"url": data_url}}]}])
    if not response.choices:
        raise ModelError("The model returned no answer.")
    choice = response.choices[0]
    if choice.finish_reason == "content_filter":
        raise ModelError("The service declined to transcribe this page.")
    text = choice.message.content or ""
    if isinstance(text, list):  # a few services return content parts
        text = "".join(part.get("text", "") for part in text if isinstance(part, dict))
    if not text.strip() and choice.finish_reason == "length":
        raise ModelError("The model used up its length limit before answering, probably by thinking at length. "
                         "In Settings, set its thinking to none or low, or choose another model.")
    usage = getattr(response, "usage", None)
    return {"text": text, "model": response.model or settings.get("model"),
            "truncated": choice.finish_reason == "length",
            "usage": {"input_tokens": getattr(usage, "prompt_tokens", None),
                      "output_tokens": getattr(usage, "completion_tokens", None)}}


def reasoning_effort(settings):
    """The reasoning_effort to send, or None to leave it to the service.

    Transcribing is reading, not reasoning: local models that think first can spend many
    minutes before writing a word, so "auto" turns thinking off for local servers.
    """
    choice = settings.get("reasoning") or "auto"
    if choice == "auto":
        return "none" if settings.get("preset") in ("lmstudio", "ollama") else None
    return None if choice == "service" else choice


def list_models(settings):
    """Model ids the service offers, for the settings page."""
    try:
        if settings.get("provider") == "anthropic":
            return sorted({m.id for m in _anthropic_client(settings).models.list()})
        if settings.get("provider") == "openai":
            return sorted({m.id for m in _openai_client(settings).models.list()})
    except ModelError:
        raise
    except Exception as exc:
        raise ModelError(friendly(exc)) from None
    return []


def test_image():
    """A small picture of known text, to check that the model can read images."""
    from PIL import Image, ImageDraw, ImageFont
    image = Image.new("RGB", (520, 140), "white")
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.load_default(size=48)
    except TypeError:  # very old Pillow
        font = ImageFont.load_default()
    draw.text((24, 40), "COPYIST 4821", fill="black", font=font)
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=92)
    return buffer.getvalue()


def test_connection(settings):
    result = transcribe(settings, test_image(), prompt="Transcribe the text in the image. Reply with the text only.")
    return {"ok": True, "reads_images": "4821" in result["text"], "reply": result["text"][:200],
            "model": result["model"], "elapsed_seconds": result["elapsed_seconds"]}


def friendly(exc: Exception) -> str:
    name = type(exc).__name__
    status = getattr(exc, "status_code", None)
    if name == "AuthenticationError" or status == 401:
        return "The service rejected the API key."
    if name == "PermissionDeniedError" or status == 403:
        return "This API key is not allowed to use that model."
    if name == "NotFoundError" or status == 404:
        return "The model or service address was not found. Check the model name and base URL."
    if name == "RateLimitError" or status == 429:
        return "The service is rate-limiting requests. Wait a little and try again, or use fewer parallel workers."
    if name in ("APITimeoutError", "Timeout"):
        return "The service did not answer in time."
    if name == "APIConnectionError":
        return "Could not reach the service. Check the address and your internet connection (or that the local model server is running)."
    if name == "BadRequestError" or status == 400:
        message = getattr(exc, "message", "") or str(exc)
        return "The service rejected the request: " + message[:300]
    if status and status >= 500:
        return f"The service had an internal error ({status}). Try again later."
    if name == "CredentialsError":
        return "No API key found. Paste one in Settings."
    return f"{name}: {str(exc)[:300]}"
