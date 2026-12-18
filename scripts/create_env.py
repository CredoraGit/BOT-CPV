"""Creates .env from .env.example, with new random secrets.

If .env already exists, only settings that are missing from it are added. Existing values are
never changed, so this is safe to run after every update.
With --print, it only shows new secrets for another server, and changes nothing.
"""

import base64
import re
import secrets
import sys
from pathlib import Path

root = Path(__file__).resolve().parent.parent
target = root / ".env"


def new_value(name: str) -> str:
    if name == "ENCRYPTION_KEYS":
        return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
    # Only our own secrets. Keys from vendors stay empty until you fill them in.
    if name in {"DB_OWNER_PASSWORD", "DB_APP_PASSWORD", "FINGERPRINT_KEY", "BACKUP_PASSPHRASE"}:
        return secrets.token_urlsafe(32)
    return ""


if "--print" in sys.argv:
    # For a server where the settings are typed in, such as Coolify. .env is not touched.
    for name in (
        "DB_OWNER_PASSWORD",
        "DB_APP_PASSWORD",
        "ENCRYPTION_KEYS",
        "FINGERPRINT_KEY",
        "BACKUP_PASSPHRASE",
    ):
        print(f"{name}={new_value(name)}")
    sys.exit()

template = (root / ".env.example").read_text(encoding="utf-8")
existing = target.read_text(encoding="utf-8") if target.exists() else ""

if existing:
    present = set(re.findall(r"^(\w+)=", existing, flags=re.M))
    settings = re.findall(r"^(\w+)=(.*)$", template, flags=re.M)
    missing = [(name, value) for name, value in settings if name not in present]
    added = [name for name, _ in missing]
    if missing:
        lines = "".join(f"{name}={value or new_value(name)}\n" for name, value in missing)
        with target.open("a", encoding="utf-8") as file:
            file.write(("" if existing.endswith("\n") else "\n") + lines)
else:
    added = re.findall(r"^(\w+)=", template, flags=re.M)
    filled = re.sub(r"^(\w+)=$", lambda m: f"{m[1]}={new_value(m[1])}", template, flags=re.M)
    target.write_text(filled, encoding="utf-8")

print("Added to .env: " + (", ".join(added) or "nothing, it is already complete"))
