from src.text import slugify


def test_lowercase_and_spaces():
    assert slugify("Hello World") == "hello-world"


def test_already_a_slug():
    assert slugify("release-notes") == "release-notes"
