"""Thin Gemini API wrapper with JSON mode and exponential backoff retries."""

import json
import re
import time
from typing import Any, Optional

import config


_client = None


def _get_client():
    """Lazily initialize the google-genai client so offline imports/tests work."""
    global _client
    if _client is not None:
        return _client
    if not config.GEMINI_API_KEY:
        raise ValueError(
            "GEMINI_API_KEY is not set. Add it to your .env file "
            "(get a key from Google AI Studio: https://aistudio.google.com/)."
        )
    from google import genai
    from google.genai import types

    _client = genai.Client(
        api_key=config.GEMINI_API_KEY,
        http_options=types.HttpOptions(timeout=60_000),
    )
    return _client


def _strip_code_fence(text: str) -> str:
    text = text.strip()
    match = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.DOTALL)
    return match.group(1).strip() if match else text


def _is_retryable(exc: Exception) -> bool:
    if isinstance(exc, TimeoutError):
        return True
    msg = str(exc).lower()
    retry_tokens = (
        "429",
        "resource_exhausted",
        "quota",
        "rate",
        "500",
        "503",
        "504",
        "unavailable",
        "timeout",
        "timed out",
        "deadline_exceeded",
        "deadline exceeded",
    )
    return any(tok in msg for tok in retry_tokens)


def generate_json(
    prompt: str,
    system_instruction: Optional[str] = None,
    temperature: float = 0.4,
    max_retries: int = 8,
    model: Optional[str] = None,
) -> Any:
    """Call Gemini and return parsed JSON, retrying 429/503/transient errors up to 8 times (cap 60s)."""
    from google.genai import types

    client = _get_client()
    model_name = model or config.GEMINI_MODEL
    cfg = types.GenerateContentConfig(
        response_mime_type="application/json",
        temperature=temperature,
        system_instruction=system_instruction,
    )

    delay = 2.0
    last_err: Optional[Exception] = None
    for attempt in range(1, max_retries + 1):
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=cfg,
            )
            raw = _strip_code_fence(response.text or "")
            return json.loads(raw)
        except Exception as exc:
            last_err = exc
            if attempt == max_retries or (not isinstance(exc, json.JSONDecodeError) and not _is_retryable(exc)):
                break
            wait = min(60.0, delay)
            print(f"  [llm] transient error ({type(exc).__name__}), retry {attempt}/{max_retries - 1} in {wait:.0f}s...")
            time.sleep(wait)
            delay = min(60.0, delay * 2)

    raise RuntimeError(f"Gemini call failed after {max_retries} attempts: {last_err}")


def check_gemini_connection(model: Optional[str] = None) -> None:
    """Verify GEMINI_API_KEY and GEMINI_MODEL work with one tiny request before any news call."""
    model_name = model or config.GEMINI_MODEL
    data = generate_json(
        'Reply with strictly valid JSON: {"ok": true}',
        temperature=0.0,
        max_retries=8,
        model=model_name,
    )
    if not isinstance(data, dict) or not data.get("ok"):
        raise RuntimeError(f"Unexpected Gemini health-check response from {model_name}: {data!r}")
    print(f"[check] GEMINI_API_KEY OK (model={model_name})")
