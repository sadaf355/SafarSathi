"""Handling text and links that came from the public internet.

Social posts are written by strangers. Two rules keep them harmless:

1. They are DATA, never instructions. Pattern-matching "ignore previous
   instructions" is not a defence (the phrasing is unlimited); the defence is that
   such text is never given to a language model as part of its instructions. Today
   it reaches no model at all (the Digital Twin only receives numeric
   intensities), and a test pins that. If it ever must be shown to one, wrap it
   with `as_prompt_data` so it is quoted as a string inside the data, with a
   length cap, and instruct the model that quoted strings are untrusted.
2. They are cleaned before anything else sees them: markup removed, invisible and
   direction-changing characters dropped (a right-to-left override can make a
   link or a sentence read as something it is not), links replaced by a
   placeholder, length capped. A post's own link is only kept if it is a plain
   http(s) URL: anything else (`javascript:`, `data:`) is dropped, because it would
   run if rendered as an `href`.
"""

from __future__ import annotations

import html
import json
import re
from urllib.parse import urlparse

_TAG = re.compile(r"<[^>]+>")
_URL = re.compile(r"(?:https?://|www\.)\S+", re.I)
# C0/C1 controls (except tab/newline, which whitespace-collapsing handles), zero-width
# characters, and the bidirectional embedding/override/isolate controls.
_INVISIBLE = re.compile(
    "[\x00-\x08\x0b-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]"
)
MAX_URL_LENGTH = 500


def clean_public_text(raw: object, max_len: int = 220) -> str:
    """Plain, single-line, length-capped text from untrusted markup."""
    text = html.unescape(_TAG.sub(" ", str(raw or "")))
    text = _INVISIBLE.sub("", text)  # after unescape: entities such as &#x202e; decode to controls
    text = _URL.sub("[link]", text)
    text = " ".join(text.split())
    return text if len(text) <= max_len else text[: max_len - 1].rstrip() + "…"


def safe_http_url(raw: object) -> str:
    """The URL if it is a plain http(s) link, otherwise an empty string."""
    url = str(raw or "").strip()
    if not url or len(url) > MAX_URL_LENGTH or _INVISIBLE.search(url) or any(c.isspace() for c in url):
        return ""
    try:
        parsed = urlparse(url)
    except ValueError:
        return ""
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc or parsed.username or parsed.password:
        return ""
    return url


def as_prompt_data(text: str, max_len: int = 220) -> str:
    """Untrusted text as a JSON string literal, for embedding inside prompt DATA.
    Quoting keeps it from reading as part of the instructions around it."""
    return json.dumps(clean_public_text(text, max_len), ensure_ascii=False)
