import urllib.parse
import urllib.request
import json
import logging
from typing import Optional

logger = logging.getLogger(__name__)

SUPPORTED_LANGUAGES = {
    "eng": "en",
    "en": "en",
    "esp": "es",
    "es": "es",
    "fra": "fr",
    "fr": "fr",
    "port": "pt",
    "pt": "pt",
    "cat": "ca",
    "ca": "ca",
}

_CACHE: dict[tuple[str, str], str] = {}


def _provider_clients5(text: str, target_code: str) -> Optional[str]:
    try:
        url = (
            "https://clients5.google.com/translate_a/t"
            f"?client=dict-chrome-ex&sl=en&tl={target_code}&q={urllib.parse.quote(text)}"
        )
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=6) as res:
            if res.status == 200:
                data = json.loads(res.read().decode("utf-8"))
                if isinstance(data, list) and data:
                    item = data[0]
                    if isinstance(item, str) and item:
                        return item
                    if isinstance(item, (list, tuple)) and item and isinstance(item[0], str):
                        return item[0]
    except Exception as e:
        logger.debug(f"clients5 translation error: {e}")
    return None


def _provider_google_at(text: str, target_code: str) -> Optional[str]:
    try:
        url = (
            "https://translate.googleapis.com/translate_a/single"
            f"?client=at&sl=en&tl={target_code}&dt=t&q={urllib.parse.quote(text)}"
        )
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=6) as res:
            if res.status == 200:
                data = json.loads(res.read().decode("utf-8"))
                if isinstance(data, list) and data and isinstance(data[0], list):
                    sentences = [s[0] for s in data[0] if isinstance(s, list) and s and isinstance(s[0], str)]
                    if sentences:
                        return "".join(sentences)
    except Exception as e:
        logger.debug(f"google_at translation error: {e}")
    return None


def translate_text(text: Optional[str], target_lang: str) -> Optional[str]:
    if not text or not text.strip():
        return text

    code = target_lang.strip().lower()
    norm = SUPPORTED_LANGUAGES.get(code, code)
    if norm == "en":
        return text

    cache_key = (text, norm)
    if cache_key in _CACHE:
        return _CACHE[cache_key]

    for provider in (_provider_clients5, _provider_google_at):
        translated = provider(text, norm)
        if translated and translated.strip():
            _CACHE[cache_key] = translated
            return translated

    return text
