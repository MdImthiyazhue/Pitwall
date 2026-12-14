"""Gemini over plain REST (no SDK), with function calling."""
from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable

import requests

from ..config import SETTINGS

log = logging.getLogger(__name__)
URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:streamGenerateContent?alt=sse"


class LLMError(RuntimeError):
    pass


class RateLimited(LLMError):
    pass


def available() -> bool:
    return bool(SETTINGS.gemini_api_key)


_working: list[str] = []          # the model that answered last, tried first next time


def models() -> list[str]:
    order = _working + [SETTINGS.gemini_model] + SETTINGS.gemini_fallbacks
    return list(dict.fromkeys(m for m in order if m))


def generate(contents: list[dict], system: str, tools: list[dict], temperature: float = 0.3,
             on_text: Callable[[str], None] | None = None, allow_tools: bool = True) -> dict:
    """One model turn, streamed. Returns the model's content (role 'model', parts with text and/or functionCall).

    on_text receives answer text as it is generated. Overloaded (503) or retired (404) models are skipped in
    favour of the next configured one, as long as nothing has been streamed yet.
    """
    config = {"temperature": temperature, "maxOutputTokens": 4096}
    if SETTINGS.gemini_thinking:
        config["thinkingConfig"] = {"thinkingLevel": SETTINGS.gemini_thinking}
    body = {"systemInstruction": {"parts": [{"text": system}]}, "contents": contents, "tools": tools, "generationConfig": config}
    if not allow_tools:                                  # the last step must produce the written answer
        body["toolConfig"] = {"functionCallingConfig": {"mode": "NONE"}}
    last_error: LLMError | None = None
    for model in models():
        for attempt in range(3):
            try:
                r = requests.post(URL.format(model=model), json=body, timeout=120, stream=True,
                                  headers={"x-goog-api-key": SETTINGS.gemini_api_key, "Content-Type": "application/json"})
            except requests.RequestException as exc:
                last_error = LLMError(f"Could not reach the AI service ({type(exc).__name__}).")
                continue
            if r.status_code in (500, 502, 503, 504):
                last_error = LLMError(f"The AI model {model} is overloaded right now.")
                if attempt == 0:
                    time.sleep(1.5)
                continue
            if r.status_code == 404:
                last_error = LLMError(f"The AI model {model} is not available.")
                break
            if r.status_code == 429:
                raise RateLimited("The AI service's rate limit was reached. Try again in a minute.")
            if r.status_code == 400 and "thinking" in r.text.lower() and "thinkingConfig" in body["generationConfig"]:
                body["generationConfig"].pop("thinkingConfig")          # this model does not take a thinking level
                continue
            if r.status_code >= 400:
                try:
                    msg = r.json().get("error", {}).get("message", r.text[:300])
                except ValueError:
                    msg = r.text[:300]
                raise LLMError(f"AI service error {r.status_code}: {msg}")
            r.encoding = "utf-8"                    # the event stream does not declare a charset
            content = _read_stream(r, on_text)
            if model not in _working[:1]:
                _working[:] = [model]
            return content
    raise last_error or LLMError("No AI model is available.")


def _read_stream(r: requests.Response, on_text: Callable[[str], None] | None) -> dict:
    """Merge server-sent chunks into one content. Consecutive text parts are joined; other parts are kept."""
    parts: list[dict] = []
    blocked = None
    for line in r.iter_lines(decode_unicode=True):
        if not line or not line.startswith("data:"):
            continue
        try:
            chunk = json.loads(line[5:].strip())
        except ValueError:
            continue
        blocked = blocked or (chunk.get("promptFeedback") or {}).get("blockReason")
        for cand in chunk.get("candidates") or []:
            for part in (cand.get("content") or {}).get("parts", []):
                if "text" in part and not part.get("thought"):
                    if on_text and part["text"]:
                        on_text(part["text"])
                    if parts and "text" in parts[-1] and not parts[-1].get("thought") and set(parts[-1]) <= {"text", "thoughtSignature"}:
                        parts[-1]["text"] += part["text"]
                        if part.get("thoughtSignature"):
                            parts[-1]["thoughtSignature"] = part["thoughtSignature"]
                        continue
                parts.append(dict(part))
    if not parts and blocked:
        raise LLMError(f"The AI service returned no answer ({blocked}).")
    return {"role": "model", "parts": parts}
