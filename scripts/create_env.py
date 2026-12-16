"""Creates .env from .env.example and fills empty *_PASSWORD values with random ones."""

import re
import secrets
from pathlib import Path

root = Path(__file__).resolve().parent.parent
target = root / ".env"
if target.exists():
    raise SystemExit(".env already exists. Nothing changed.")

template = (root / ".env.example").read_text(encoding="utf-8")
filled = re.sub(
    r"^(\w+_PASSWORD)=$", lambda m: f"{m[1]}={secrets.token_urlsafe(32)}", template, flags=re.M
)
target.write_text(filled, encoding="utf-8")
print("Created .env with new random passwords.")
