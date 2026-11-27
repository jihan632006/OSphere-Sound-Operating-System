"""Optional LLM fallback for intent understanding.

Used only when the rules are not confident enough *and* the user configured an
OpenAI-compatible endpoint (``OSPHERE_LLM=1`` + ``OSPHERE_LLM_API_KEY``).

Design rules:
* the model may only pick from :class:`osphere.intents.Intent`;
* its slot values are treated as untrusted text - the command layer validates
  them again before they reach an argv;
* any failure returns ``None`` so the pipeline falls back to the rules.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request

from osphere.config import Config
from osphere.intents import Intent, Understanding

_SYSTEM_PROMPT = """You are the intent classifier of OSphere, a voice assistant for Ubuntu.
Map the user's sentence to exactly one intent from this list:
{intents}

Reply with ONLY a JSON object, no markdown:
{{"intent": "<INTENT>", "slots": {{...}}, "confidence": <0.0-1.0>}}

Slot names per intent:
- OPEN_APP / CLOSE_APP: "app" (one of: {apps})
- OPEN_WEBSITE: "url" (http/https only)
- SEARCH_WEB: "query" (plain text)
- CREATE_FOLDER / CREATE_FILE: "name" (bare name, no slashes)
- DELETE / READ_FILE: "path" (relative to the user's workspace)
- WRITE_FILE: "path" + "content" (+ optional "mode": "append")
- RENAME / COPY: "source" + "target" (both relative)
- FIND_FILE: "name" (part of the name, no slashes)
- LIST_FILES: "path" (optional, relative)
- VOLUME / BRIGHTNESS: "action" (VOLUME: up | down | mute | unmute,
  BRIGHTNESS: up | down)
- MEDIA: "action" (play | pause | toggle | next | previous | stop)
- everything else: {{}}

Never invent extra intents or shell commands. If nothing fits use UNKNOWN.
"""

_JSON_RE = re.compile(r"\{.*\}", re.DOTALL)


def _extract_json(text: str) -> dict | None:
    match = _JSON_RE.search(text or "")
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def understand_with_llm(
    text: str,
    config: Config,
    allowed_apps: set[str],
) -> Understanding | None:
    """Ask an OpenAI-compatible chat endpoint for an intent, or return ``None``."""
    if not text.strip() or not config.llm_api_key:
        return None

    intents = ", ".join(i.value for i in Intent)
    system = _SYSTEM_PROMPT.format(intents=intents, apps=", ".join(sorted(allowed_apps)))
    payload = {
        "model": config.llm_model,
        "temperature": 0,
        "max_tokens": 120,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": text},
        ],
    }

    url = config.llm_base_url.rstrip("/") + "/chat/completions"
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {config.llm_api_key}",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=config.llm_timeout) as response:
            body = json.loads(response.read().decode("utf-8"))
        content = body["choices"][0]["message"]["content"]
    except (urllib.error.URLError, KeyError, IndexError, ValueError, OSError):
        return None

    data = _extract_json(content)
    if not data:
        return None

    try:
        intent = Intent(str(data.get("intent", "")).strip().upper())
    except ValueError:
        return None

    raw_slots = data.get("slots") or {}
    if not isinstance(raw_slots, dict):
        return None
    slots = {
        str(key): str(value)
        for key, value in raw_slots.items()
        if isinstance(value, (str, int, float)) and str(value).strip()
    }

    try:
        confidence = float(data.get("confidence", 0.6))
    except (TypeError, ValueError):
        confidence = 0.6
    confidence = max(0.0, min(1.0, confidence))

    return Understanding(intent, slots, confidence, text, "llm")
