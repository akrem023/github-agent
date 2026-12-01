"""Reading files from GitHub, including files above the inline size limit."""

import base64
from types import SimpleNamespace

import pytest

import tools


def b64(text):
    return base64.b64encode(text.encode()).decode()


def inline(text):
    return SimpleNamespace(
        encoding="base64", content=b64(text), sha="inline", size=len(text), path="README.md"
    )


def large(sha="blob-sha", size=2_000_000):
    """What the contents API returns for a file above 1 MB: no inline content."""
    return SimpleNamespace(encoding="none", content="", sha=sha, size=size, path="README.md")


class FakeRepo:
    def __init__(self, readme=None, files=None, blobs=None):
        self.readme = readme
        self.files = files or {}
        self.blobs = blobs or {}
        self.blob_requests = []

    def get_readme(self):
        return self.readme

    def get_contents(self, path):
        if path == "":
            return [SimpleNamespace(name=name) for name in self.files]
        return self.files[path]

    def get_git_blob(self, sha):
        self.blob_requests.append(sha)
        return self.blobs[sha]


@pytest.fixture
def repo(monkeypatch):
    holder = {}
    monkeypatch.setattr(
        tools, "gh", lambda: SimpleNamespace(get_repo=lambda name: holder["repo"])
    )
    return holder


def blob(text):
    return SimpleNamespace(encoding="base64", content=b64(text))


def test_a_readme_above_1mb_is_read_through_the_blob_api(repo):
    text = "word " * 3000
    repo["repo"] = FakeRepo(readme=large("r1"), blobs={"r1": blob(text)})

    result = tools.read_readme("psf/requests")

    assert result["found"] is True
    assert result["path"] == "README.md"
    assert result["word_count"] == 3000
    assert result["truncated"] is True
    assert result["text"] == text[: tools.MAX_README_CHARS]
    assert repo["repo"].blob_requests == ["r1"]


def test_a_small_readme_does_not_touch_the_blob_api(repo):
    repo["repo"] = FakeRepo(readme=inline("# Title\n\nHello there."))

    result = tools.read_readme("psf/requests")

    assert result["word_count"] == 4
    assert repo["repo"].blob_requests == []


def test_a_dependency_file_above_1mb_is_read_through_the_blob_api(repo):
    repo["repo"] = FakeRepo(
        files={"requirements.txt": large("d1")},
        blobs={"d1": blob("requests==2.32.3\n")},
    )

    result = tools.read_dependencies("psf/requests")

    assert result["files"][0]["name"] == "requirements.txt"
    assert result["files"][0]["text"] == "requests==2.32.3\n"


def test_a_file_that_is_too_large_is_reported_not_downloaded(repo):
    repo["repo"] = FakeRepo(
        readme=large("huge", size=tools.MAX_READ_BYTES + 1),
        blobs={"huge": blob("never read")},
    )

    with pytest.raises(ValueError, match="too large"):
        tools.read_readme("psf/requests")

    assert repo["repo"].blob_requests == []


def test_a_blob_that_is_not_base64_is_an_error_not_an_empty_file(repo):
    repo["repo"] = FakeRepo(
        readme=large("r1"),
        blobs={"r1": SimpleNamespace(encoding="utf-8", content="text")},
    )

    with pytest.raises(ValueError):
        tools.read_readme("psf/requests")


def test_a_file_without_inline_content_cannot_be_decoded_without_a_repository():
    with pytest.raises(ValueError):
        tools._decode(large())
