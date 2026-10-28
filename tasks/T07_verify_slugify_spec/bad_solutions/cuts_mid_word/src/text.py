"""Text helpers for URLs."""

import re
import unicodedata


def slugify(title, max_length=50):
    """Correct except rule 5: truncates in the middle of a word."""
    ascii_text = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")
    return slug[:max_length].rstrip("-")
