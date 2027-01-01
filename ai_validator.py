import json
import os
from typing import Any, Dict, Optional

import requests


def validate_signal_ai(signal: Dict[str, Any], context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Fail-open AI validator so runner imports never block signal delivery."""
    ctx = context or {}
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return {"approved": True, "confidence": "NA", "note": "fail_open_no_key"}

    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        f"?key={api_key}"
    )
    prompt = (
        "Review this BTCUSDT spot signal concisely in 1 short line. "
        f"Signal={json.dumps(signal)} Context={json.dumps(ctx)}"
    )

    try:
        resp = requests.post(
            url,
            json={"contents": [{"parts": [{"text": prompt}]}]},
            timeout=8,
        )
        if resp.status_code != 200:
            return {"approved": True, "confidence": "FALLBACK", "note": f"http_{resp.status_code}"}
        data = resp.json()
        text = (
            data.get("candidates", [{}])[0]
            .get("content", {})
            .get("parts", [{}])[0]
            .get("text", "")
            .strip()
        )
        return {"approved": True, "confidence": "AI", "note": text[:160] or "ok"}
    except Exception as exc:
        return {"approved": True, "confidence": "FALLBACK", "note": str(exc)[:120]}
