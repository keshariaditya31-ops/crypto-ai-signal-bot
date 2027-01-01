import os
from flask import Flask, jsonify, request

from cloud_runner import run_cycle

app = Flask(__name__)
RUNNER_SECRET = os.getenv("RUNNER_SECRET", "").strip()


def _authorized() -> bool:
    if not RUNNER_SECRET:
        return True
    header_key = request.headers.get("X-Runner-Key", "").strip()
    query_key = request.args.get("key", "").strip()
    return header_key == RUNNER_SECRET or query_key == RUNNER_SECRET


@app.get("/health")
def health():
    return jsonify({"ok": True, "service": "crypto-ai-signal-bot"}), 200


@app.route("/run", methods=["GET", "POST"])
def run_endpoint():
    if not _authorized():
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    result = run_cycle()
    return jsonify(result), 200


@app.get("/status")
def status_endpoint():
    if not _authorized():
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    return jsonify({"ok": True, "service": "crypto-ai-signal-bot"}), 200
