#!/usr/bin/env python3
# =============================================================================
# CASPER DASHBOARD SERVER
# Serves the performance dashboard and its JSON data API.
# Runs as systemd service `casperdash` on port 8080.
#
# Endpoints:
#   GET /                → dashboard.html
#   GET /api/dashboard   → dashboard_data.json (written by the bot)
# =============================================================================

import os
import json
from flask import Flask, jsonify, send_file

DASHBOARD_DATA_FILE = "/root/dashboard_data.json"
DASHBOARD_HTML      = "/root/dashboard.html"

app = Flask(__name__)


@app.after_request
def add_headers(resp):
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.route("/")
def index():
    return send_file(DASHBOARD_HTML)


@app.route("/api/dashboard")
def dashboard_data():
    if not os.path.exists(DASHBOARD_DATA_FILE):
        return jsonify({"error": "no data yet"}), 404
    with open(DASHBOARD_DATA_FILE) as f:
        return jsonify(json.load(f))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080)
