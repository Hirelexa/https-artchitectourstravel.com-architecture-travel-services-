"""Captcha-free bot trap for the public inquiry form (honeypot + minimum fill time).

The Tours/Trips forms add a hidden "website" input that people never see or
fill, and send how long the form was open (``formElapsedMs``). Bots fill every
input and submit within milliseconds. A trapped submission gets the normal
success response but is NOT stored, emailed or synced, so the bot learns
nothing. Per-IP rate limiting stays in ``main._inquiry_rate_limited``.

Clients that send neither field (booking modal, older builds, API callers) are
unaffected: ``formElapsedMs`` is only judged when present.
"""
import os
from typing import Optional

MIN_FILL_MS = int(os.getenv("INQUIRY_MIN_FILL_MS", "2000"))


def is_bot_submission(honeypot: Optional[str], elapsed_ms: Optional[int]) -> Optional[str]:
    """Returns the reason a submission looks automated, or None if it is fine."""
    if honeypot and honeypot.strip():
        return "honeypot"
    if elapsed_ms is not None and elapsed_ms < MIN_FILL_MS:
        return "too_fast"
    return None
