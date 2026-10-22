import urllib.parse
import urllib.request
import json
import logging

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


def _provider_clients5(text: str, target_code: str) -> str | None:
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


def _provider_google_at(text: str, target_code: str) -> str | None:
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
                    translated = "".join([part[0] for part in data[0] if part and len(part) > 0 and part[0]])
                    if translated:
                        return translated
    except Exception as e:
        logger.debug(f"google_at translation error: {e}")
    return None


def _provider_mymemory(text: str, target_code: str) -> str | None:
    if len(text) > 450:
        return None
    try:
        url = (
            "https://api.mymemory.translated.net/get"
            f"?q={urllib.parse.quote(text)}&langpair=en|{target_code}"
        )
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=6) as res:
            if res.status == 200:
                data = json.loads(res.read().decode("utf-8"))
                out = (data.get("responseData") or {}).get("translatedText")
                if out and "QUERY LENGTH LIMIT" not in out.upper() and "MYMEMORY WARNING" not in out.upper():
                    return out
    except Exception as e:
        logger.debug(f"mymemory translation error: {e}")
    return None


def _translate_single_chunk(text: str, target_code: str) -> str:
    key = (text, target_code)
    if key in _CACHE:
        return _CACHE[key]

    for provider in (_provider_clients5, _provider_google_at, _provider_mymemory):
        try:
            res = provider(text, target_code)
            if res:
                _CACHE[key] = res
                return res
        except Exception:
            continue

    return text


def translate_text(text: str, target_lang: str) -> str:
    if not text or not target_lang:
        return text

    lang_clean = target_lang.strip().lower()
    target_code = SUPPORTED_LANGUAGES.get(lang_clean)
    if not target_code or target_code == "en":
        return text

    text_clean = text.strip()
    if not text_clean:
        return text

    # Handle multi-paragraph / newline structured text
    if "\n\n" in text:
        parts = text.split("\n\n")
        translated_parts = [
            _translate_single_chunk(p.strip(), target_code) if p.strip() else p
            for p in parts
        ]
        return "\n\n".join(translated_parts)
    elif "\n" in text:
        lines = text.split("\n")
        translated_lines = [
            _translate_single_chunk(line.strip(), target_code) if line.strip() else line
            for line in lines
        ]
        return "\n".join(translated_lines)

    return _translate_single_chunk(text_clean, target_code)
