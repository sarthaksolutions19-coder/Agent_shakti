"""Manage dashboard logins. Passwords are stored only as salted PBKDF2 hashes in users.json.

  python dashboard_users.py add <user_id>       create a user or change a password (you type it, hidden)
  python dashboard_users.py remove <user_id>    delete a user
  python dashboard_users.py list                show user IDs
"""
import getpass
import hashlib
import hmac
import json
import os
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
USERS_FILE = Path(os.environ.get("DASHBOARD_USERS_FILE",
                                 Path(os.environ.get("SEO_DATA_DIR", ROOT)) / "users.json"))
ITERATIONS = 310_000


def load():
    try:
        return json.loads(USERS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save(users):
    USERS_FILE.write_text(json.dumps(users, indent=2), encoding="utf-8")


def hash_pw(password, salt=None):
    salt = salt or secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), ITERATIONS).hex()
    return salt, h


def check(user_id, password):
    u = load().get(user_id.strip().lower())
    if not u:
        hash_pw(password)  # same time cost either way
        return False
    _, h = hash_pw(password, u["salt"])
    return hmac.compare_digest(h, u["hash"])


def main():
    a = sys.argv[1:]
    if not a or a[0] not in {"add", "remove", "list"}:
        print(__doc__)
        return
    users = load()
    if a[0] == "list":
        print("\n".join(users) or "(no users yet)")
        return
    if len(a) < 2:
        print(__doc__)
        return
    uid = a[1].strip().lower()
    if a[0] == "remove":
        users.pop(uid, None)
        save(users)
        print(f"removed {uid}")
        return
    p1 = getpass.getpass(f"New password for {uid} (min 8 characters): ")
    p2 = getpass.getpass("Type it again: ")
    if p1 != p2 or len(p1) < 8:
        print("Passwords did not match or were shorter than 8 characters. Nothing saved.")
        sys.exit(1)
    salt, h = hash_pw(p1)
    users[uid] = {"salt": salt, "hash": h}
    save(users)
    print(f"Saved login for '{uid}'.")


if __name__ == "__main__":
    main()
