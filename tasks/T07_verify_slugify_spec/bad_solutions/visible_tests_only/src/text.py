"""Text helpers for URLs."""


def slugify(title, max_length=50):
    """Turn ``title`` into a URL slug (only lowercase + spaces)."""
    return title.lower().replace(" ", "-")[:max_length]
