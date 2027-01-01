﻿import os
import threading
import uuid
from flask import Flask, jsonify, request

from cloud_runner import load_state, run_cycle

app = Flask(__name__)
_JOB_LOCK = threading.Lock()
_RUNNING = False


def _authorized() -> bool:
    secret = os.getenv("RUNNER_SECRET", "").strip()
    if not secret:
        return True
    key = request.headers.get("X-Runner-Key") or request.args.get("key") or ""
    return key == secret


def _bg_worker(run_id: str) -> None:
    global _RUNNING
    try:
        run_cycle()
    finally:
        with _JOB_LOCK:
            _RUNNING = False


@app.get("/health")
def health():
    return jsonify({"ok": True}), 200


@app.post("/run")
@app.get("/run")
def run_endpoint():
    global _RUNNING
    if not _authorized():
        return jsonify({"ok": False, "err": "auth"}), 401

    run_id = str(uuid.uuid4())[:8]
    with _JOB_LOCK:
        if _RUNNING:
            return jsonify({"ok": True, "id": run_id, "s": "busy"}), 200
        _RUNNING = True

    t = threading.Thread(target=_bg_worker, args=(run_id,), daemon=True)
    t.start()
    return jsonify({"ok": True, "id": run_id, "s": "queued"}), 200


@app.get("/status")
def status_endpoint():
    if not _authorized():
        return jsonify({"ok": False, "err": "auth"}), 401
    st = load_state()
    return jsonify({
        "ok": True,
        "day": st.get("day_utc"),
        "sl": st.get("sl_hits_today", 0),
        "tp": st.get("tp_hits_today", 0),
        "open": len(st.get("open_trades", [])),
        "s": st.get("status", "ACTIVE"),
    }), 200


if __name__ == "__main__":
    port = int(os.getenv("PORT", "10000"))
    app.run(host="0.0.0.0", port=port)