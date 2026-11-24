"""Allow-list sanitizer for admin rich text (trip "About this trip", custom
paragraphs, email template bodies).

The admin editors produce simple HTML (bold, italic, underline, lists, links).
Only those tags survive; every attribute except a safe ``href`` on links is
dropped, and script/style content is removed entirely. Standard library only.
"""
from __future__ import annotations

import html
import re
from html.parser import HTMLParser

ALLOWED_TAGS = {
    "p", "br", "strong", "b", "em", "i", "u", "s", "ul", "ol", "li", "a",
    "h3", "h4", "blockquote",
}
RENAME = {"h1": "h3", "h2": "h3", "h5": "h4", "h6": "h4", "div": "p"}
DROP_CONTENT = {"script", "style", "iframe", "object", "embed", "template", "noscript", "svg", "math", "head", "title"}
VOID = {"br"}
_SAFE_HREF = re.compile(r"^(https?:|mailto:|tel:|/(?!/)|#)", re.I)


class _Sanitizer(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.stack: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in DROP_CONTENT:
            self.skip += 1
            return
        if self.skip:
            return
        name = RENAME.get(tag, tag)
        if name not in ALLOWED_TAGS:
            return
        if name in VOID:
            self.out.append("<br>")
            return
        if name == "a":
            href = next((v for k, v in attrs if k.lower() == "href" and v), "") or ""
            href = href.strip()
            if href and _SAFE_HREF.match(href):
                extra = ' target="_blank" rel="noopener noreferrer"' if href.lower().startswith("http") else ""
                self.out.append(f'<a href="{html.escape(href, quote=True)}"{extra}>')
            else:
                self.out.append("<a>")
        else:
            self.out.append(f"<{name}>")
        self.stack.append(name)

    def handle_startendtag(self, tag, attrs):
        if tag.lower() == "br" and not self.skip:
            self.out.append("<br>")

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in DROP_CONTENT:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip:
            return
        name = RENAME.get(tag, tag)
        if name not in ALLOWED_TAGS or name in VOID:
            return
        if name in self.stack:
            # Close anything left open inside it, so the output stays balanced.
            while self.stack:
                top = self.stack.pop()
                self.out.append(f"</{top}>")
                if top == name:
                    break

    def handle_data(self, data):
        if not self.skip:
            self.out.append(html.escape(data, quote=False))

    def result(self) -> str:
        while self.stack:
            self.out.append(f"</{self.stack.pop()}>")
        return "".join(self.out)


def sanitize_rich_html(value) -> str:
    """Sanitized HTML, or "" for empty input. Plain text passes through escaped."""
    if not value or not isinstance(value, str):
        return ""
    parser = _Sanitizer()
    try:
        parser.feed(value)
        parser.close()
    except Exception:  # noqa: BLE001 — malformed markup: fall back to plain text
        return html.escape(re.sub(r"<[^>]+>", " ", value))
    out = parser.result()
    out = re.sub(r"<p>(\s|&nbsp;|\xa0|<br>)*</p>", "", out)
    return out.strip()


def html_to_text(value) -> str:
    """Readable plain text of rich HTML (paragraphs separated by blank lines)."""
    if not value or not isinstance(value, str):
        return ""
    text = re.sub(r"(?i)<br\s*/?>", "\n", value)
    text = re.sub(r"(?i)</(p|h[1-6]|blockquote|div)>", "\n\n", text)
    text = re.sub(r"(?i)<li[^>]*>", "\n• ", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    text = re.sub(r"[ \t\xa0]+", " ", text)
    text = re.sub(r"\n[ \t]+", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


_TAG_SPLIT = re.compile(r"(<[^>]+>)")


def translate_html(db, value: str, lang) -> str:
    """Machine-translate the text between tags, keeping the markup intact."""
    if not value or not lang:
        return value
    from .translator import translate_texts_cached

    parts = _TAG_SPLIT.split(value)
    texts = [html.unescape(p) for p in parts if p and not p.startswith("<") and p.strip()]
    if not texts:
        return value
    mapping = translate_texts_cached(db, texts, lang)
    out = []
    for p in parts:
        if not p or p.startswith("<") or not p.strip():
            out.append(p)
            continue
        src = html.unescape(p)
        lead = src[: len(src) - len(src.lstrip())]
        trail = src[len(src.rstrip()):]
        translated = mapping.get(src, src)
        out.append(html.escape(lead + translated.strip() + trail, quote=False))
    return "".join(out)
