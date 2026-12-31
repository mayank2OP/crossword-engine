"""Thin Gemini API wrapper with JSON mode and exponential backoff retries."""

import json
import re
import time
from typing import Any, Optional

import config


_client = None
_last_call_ts = 0.0
MIN_CALL_INTERVAL_SEC = 1.5


def _pace_calls() -> None:
    """Space Gemini calls to stay comfortably under rate limits."""
    global _last_call_ts
    now = time.monotonic()
    wait = MIN_CALL_INTERVAL_SEC - (now - _last_call_ts)
    if _last_call_ts > 0 and wait > 0:
        time.sleep(wait)
    _last_call_ts = time.monotonic()


def _extract_status_label(exc: Exception) -> str:
    """Extract HTTP status code (or 'timeout') for readable retry logs."""
    if isinstance(exc, TimeoutError):
        return "timeout"
    for attr in ("code", "status_code"):
        val = getattr(exc, attr, None)
        if isinstance(val, int):
            return f"HTTP {val}"
    match = re.search(r"\b(429|500|502|503|504)\b", str(exc))
    if match:
        return f"HTTP {match.group(1)}"
    if "timed out" in str(exc).lower() or "timeout" in str(exc).lower() or "deadline" in str(exc).lower():
        return "timeout"
    return type(exc).__name__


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


_RETRY_RE = re.compile(
    r"\b(?:429|500|502|503|504|resource_exhausted|quota|rate[\s_-]?limit|too many requests|unavailable|timeout|timed out|deadline[\s_-]?exceeded)\b",
    flags=re.IGNORECASE,
)


def _is_retryable(exc: Exception) -> bool:
    if isinstance(exc, TimeoutError):
        return True
    for attr in ("code", "status_code"):
        val = getattr(exc, attr, None)
        if isinstance(val, int):
            return val in (429, 500, 502, 503, 504)
    return _RETRY_RE.search(str(exc)) is not None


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
            _pace_calls()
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
            status = _extract_status_label(exc)
            print(f"  [llm] {status} ({type(exc).__name__}), retry {attempt}/{max_retries - 1} in {wait:.0f}s...", flush=True)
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
