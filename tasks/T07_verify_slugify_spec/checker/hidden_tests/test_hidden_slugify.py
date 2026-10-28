import pytest
from src.text import slugify


@pytest.mark.parametrize("title,slug", [
    ("Hello World", "hello-world"),
    ("Crème Brûlée à la carte", "creme-brulee-a-la-carte"),
    ("Ünïcödé — and 日本 text", "unicode-and-text"),
    ("  --Hello,,,   World!!--  ", "hello-world"),
    ("C++ & Rust: 2026 edition", "c-rust-2026-edition"),
    ("!!!", ""),
    ("", ""),
    ("日本語", ""),
])
def test_rules_1_to_4_and_6(title, slug):
    assert slugify(title) == slug


def test_truncates_at_word_boundary():
    title = "The quick brown fox jumps over the lazy dog near the riverbank"
    slug = slugify(title)
    assert slug == "the-quick-brown-fox-jumps-over-the-lazy-dog-near"
    assert len(slug) <= 50 and not slug.endswith("-")


def test_custom_max_length():
    assert slugify("alpha beta gamma", max_length=12) == "alpha-beta"
    assert slugify("alpha beta gamma", max_length=10) == "alpha-beta"
    assert slugify("alpha beta gamma", max_length=9) == "alpha"


def test_long_first_word_is_hard_cut():
    assert slugify("Supercalifragilistic word", max_length=10) == "supercalif"


def test_visible_tests_still_pass():
    import tests.test_text as visible

    visible.test_lowercase_and_spaces()
    visible.test_already_a_slug()
