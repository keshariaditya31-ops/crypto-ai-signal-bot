import os
import requests

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent"


def validate_signal_ai(signal: dict, regime_meta: dict | None = None) -> dict:
    """
    Fail-open structured second opinion.
    Never blocks a signal if API key is missing, rate-limited, or errors.
    """
    if signal.get("action") not in ("BUY", "SELL"):
        return {"status": "SKIPPED", "note": "NO_TRADE"}

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return {"status": "SKIPPED", "note": "NO_KEY"}

    prompt = (
        "Reply in strictly 1 short line (max 12 words): PASS or CAUTION + reason. "
        f"Numbers only: {signal} | meta={regime_meta or {}}"
    )
    try:
        resp = requests.post(
            f"{GEMINI_URL}?key={api_key}",
            json={"contents": [{"parts": [{"text": prompt}]}]},
            timeout=6,
        )
        resp.raise_for_status()
        text = (
            resp.json()
            .get("candidates", [{}])[0]
            .get("content", {})
            .get("parts", [{}])[0]
            .get("text", "")
            .strip()
        )
        verdict = "CAUTION" if text.upper().startswith("CAUTION") else "PASS"
        return {"status": verdict, "note": text[:80] or "OK"}
    except Exception:
        return {"status": "SKIPPED", "note": "FAIL_OPEN"}
