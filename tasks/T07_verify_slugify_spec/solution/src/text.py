"""Text helpers for URLs."""

import re
import unicodedata


def slugify(title, max_length=50):
    """Turn ``title`` into a URL slug.

    Rules, in order:
    1. Accented Latin letters become their plain ASCII letter ("Crème" -> "creme"); any other
       non-ASCII character is dropped.
    2. Lowercase everything.
    3. Every run of characters that are not a-z or 0-9 becomes a single hyphen.
    4. No leading or trailing hyphens.
    5. At most ``max_length`` characters, cut only at a hyphen (never inside a word). If the
       first word alone is longer than ``max_length``, cut that word at ``max_length``.
    6. A title without any letters or digits gives the empty string.
    """
    ascii_text = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")
    if len(slug) <= max_length:
        return slug
    cut = slug[: max_length + 1]
    if "-" in cut:
        return cut[: cut.rindex("-")].rstrip("-")
    return slug[:max_length]
