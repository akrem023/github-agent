"""The external pull request flow, with GitHub replaced by fakes."""

from types import SimpleNamespace

import pytest
from github import GithubException

import tools

UPSTREAM_TIP = "u" * 40
STALE_FORK_TIP = "f" * 40


class FakeFork:
    full_name = "me/lib"
    default_branch = "main"
    owner = SimpleNamespace(login="me")

    def __init__(self, refuse_branch=False):
        self.refuse_branch = refuse_branch
        self.created_refs = []
        self.files = []
        self.deleted_refs = []

    def get_git_ref(self, ref):
        # The fork's own default branch is behind upstream.
        return SimpleNamespace(
            object=SimpleNamespace(sha=STALE_FORK_TIP),
            delete=lambda: self.deleted_refs.append(ref),
        )

    def create_git_ref(self, ref, sha):
        if self.refuse_branch:
            raise GithubException(422, {"message": "Object does not exist"}, {})
        self.created_refs.append((ref, sha))

    def get_contents(self, path, ref=None):
        raise GithubException(404, {}, {})

    def create_file(self, path, message, content, branch):
        self.files.append((path, branch, content))


class FakeUpstream:
    owner = SimpleNamespace(login="someone-else")
    default_branch = "main"

    def __init__(self):
        self.pulls = []

    def get_git_ref(self, ref):
        assert ref == "heads/main"
        return SimpleNamespace(object=SimpleNamespace(sha=UPSTREAM_TIP))

    def create_pull(self, **kwargs):
        self.pulls.append(kwargs)
        return SimpleNamespace(number=7, html_url="https://github.com/someone-else/lib/pull/7")


@pytest.fixture
def world(monkeypatch):
    upstream = FakeUpstream()
    fork = FakeFork()
    client = SimpleNamespace(
        get_repo=lambda name: upstream,
        get_user=lambda: SimpleNamespace(login="me"),
    )
    monkeypatch.setattr(tools, "contribution_gh", lambda: client)
    monkeypatch.setattr(tools, "get_or_create_fork", lambda name: (fork, False))
    return SimpleNamespace(upstream=upstream, fork=fork)


def open_pr():
    return tools.open_external_pr("someone-else/lib", "Improve the README", "body", "README.md", "# Lib\n")


def test_the_branch_starts_from_the_upstream_tip_not_the_forks_own(world):
    result = open_pr()

    (ref, sha), = world.fork.created_refs
    assert sha == UPSTREAM_TIP
    assert sha != STALE_FORK_TIP
    assert ref == f"refs/heads/{result['branch']}"
    assert world.fork.files == [("README.md", result["branch"], "# Lib\n")]
    assert world.upstream.pulls[0]["base"] == "main"
    assert world.upstream.pulls[0]["head"] == f"me:{result['branch']}"


def test_when_the_branch_cannot_be_created_nothing_is_written(world):
    world.fork.refuse_branch = True

    with pytest.raises(GithubException):
        open_pr()

    assert world.fork.files == []
    assert world.upstream.pulls == []
