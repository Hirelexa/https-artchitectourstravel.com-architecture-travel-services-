import urllib.parse
import requests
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

    try:
        import urllib3
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
        
        url = f"https://translate.googleapis.com/translate_a/single?client=gtx&sl=en&tl={target_code}&dt=t&q={urllib.parse.quote(text_clean)}"
        response = requests.get(url, timeout=5, verify=False)
        if response.status_code == 200:
            res_json = response.json()
            translated = "".join([part[0] for part in res_json[0] if part and part[0]])
            return translated
    except Exception as e:
        logger.error(f"Google Translate API call failed for '{text_clean}' to '{target_code}': {e}")
    return text
