#!/usr/bin/env python3
"""
Dashboard auth: single master password, hashed, stored outside the repo.

First run creates /root/apexalgo/dash_auth.json with a password you set via env:
    APEXALGO_SET_PASSWORD='yourpass' python3 dash_auth.py
Then delete the env var. The plaintext is never stored, only a salted hash.
"""
import os
import json
import hashlib
import secrets

AUTH_FILE = os.environ.get("APEXALGO_AUTH_FILE", "/root/apexalgo/dash_auth.json")


def _hash(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt),
                               200_000).hex()


def set_password(password):
    salt = secrets.token_hex(16)
    json.dump({"salt": salt, "hash": _hash(password, salt)},
              open(AUTH_FILE, "w"))
    os.chmod(AUTH_FILE, 0o600)


def check_password(password):
    if not os.path.exists(AUTH_FILE):
        return False
    try:
        d = json.load(open(AUTH_FILE))
        return secrets.compare_digest(_hash(password, d["salt"]), d["hash"])
    except Exception:
        return False


def is_configured():
    return os.path.exists(AUTH_FILE)


if __name__ == "__main__":
    pw = os.environ.get("APEXALGO_SET_PASSWORD")
    if not pw:
        print("Set APEXALGO_SET_PASSWORD env var to configure the password.")
    else:
        set_password(pw)
        print(f"Password set, hash stored in {AUTH_FILE}")
