"""Ids are slugs: they double as file and folder names, and they never change."""

import re
import unicodedata

ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def slugify(text: str) -> str:
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")[:60].strip("-")
