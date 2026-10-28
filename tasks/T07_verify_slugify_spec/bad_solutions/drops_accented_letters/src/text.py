"""Text helpers for URLs."""

import re


def slugify(title, max_length=50):
    """Correct except rule 1: accented letters are dropped instead of transliterated."""
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    if len(slug) <= max_length:
        return slug
    cut = slug[: max_length + 1]
    if "-" in cut:
        return cut[: cut.rindex("-")].rstrip("-")
    return slug[:max_length]
