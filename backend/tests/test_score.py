"""Health score: 100 points over six deterministic checks."""

from datetime import datetime, timedelta, timezone

import pytest
from github import GithubException

import score


def days_ago(n):
    return (datetime.now(timezone.utc) - timedelta(days=n)).isoformat()


def full_info(**overrides):
    info = {
        "license": "MIT",
        "description": "A small library.",
        "topics": ["python"],
        "pushed_at": days_ago(10),
    }
    info.update(overrides)
    return info


FULL_README = {"found": True, "word_count": 400}


def points(result):
    return {c["name"]: c["points"] for c in result["checks"]}


def test_a_complete_repository_scores_100():
    result = score.compute_score(full_info(), FULL_README, True)
    assert result["total"] == 100
    assert all(c["passed"] for c in result["checks"])


def test_an_empty_repository_scores_zero():
    result = score.compute_score({}, {}, False)
    assert result["total"] == 0
    assert not any(c["passed"] for c in result["checks"])


def test_there_are_six_checks_worth_100_points():
    result = score.compute_score(full_info(), FULL_README, True)
    assert len(result["checks"]) == 6
    assert sum(c["max"] for c in result["checks"]) == 100


def test_total_is_the_sum_of_awarded_points():
    result = score.compute_score(full_info(license=None, topics=[]), FULL_README, True)
    assert result["total"] == sum(c["points"] for c in result["checks"])
    assert result["total"] == 100 - 20 - 15


@pytest.mark.parametrize(
    "check, info, readme, community, lost",
    [
        ("License present", {"license": None}, FULL_README, True, 20),
        ("README present and 150+ words", {}, {"found": False}, True, 20),
        ("Description set", {"description": ""}, FULL_README, True, 15),
        ("Topics set", {"topics": []}, FULL_README, True, 15),
        ("Commit in last 12 months", {"pushed_at": days_ago(400)}, FULL_README, True, 15),
        ("Contributing guide or issue template", {}, FULL_README, False, 15),
    ],
)
def test_each_check_costs_its_points_when_it_fails(check, info, readme, community, lost):
    result = score.compute_score(full_info(**info), readme, community)
    assert points(result)[check] == 0
    assert result["total"] == 100 - lost


@pytest.mark.parametrize(
    "words, passed",
    [(0, False), (149, False), (150, True), (151, True)],
)
def test_readme_threshold_is_150_words(words, passed):
    readme = {"found": True, "word_count": words}
    result = score.compute_score(full_info(), readme, True)
    assert points(result)["README present and 150+ words"] == (20 if passed else 0)


def test_a_long_readme_that_was_not_found_does_not_count():
    readme = {"found": False, "word_count": 500}
    result = score.compute_score(full_info(), readme, True)
    assert points(result)["README present and 150+ words"] == 0


@pytest.mark.parametrize("age_days, passed", [(0, True), (360, True), (370, False)])
def test_recent_commit_window_is_about_a_year(age_days, passed):
    result = score.compute_score(full_info(pushed_at=days_ago(age_days)), FULL_README, True)
    assert points(result)["Commit in last 12 months"] == (15 if passed else 0)


def test_missing_push_date_counts_as_not_recent():
    result = score.compute_score(full_info(pushed_at=None), FULL_README, True)
    assert points(result)["Commit in last 12 months"] == 0


# ---- has_contributing_or_template, with a fake GitHub client ----


class FakeEntry:
    def __init__(self, name):
        self.name = name


class FakeRepo:
    def __init__(self, tree, error_status=None):
        self.tree = tree  # {"": [names], ".github": [names]}
        self.error_status = error_status

    def get_contents(self, path):
        if self.error_status is not None:
            raise GithubException(self.error_status, {}, {})
        if path not in self.tree:
            raise GithubException(404, {}, {})
        return [FakeEntry(n) for n in self.tree[path]]


class FakeClient:
    def __init__(self, repo):
        self.repo = repo
        self.asked = None

    def get_repo(self, name):
        self.asked = name
        return self.repo


def community(monkeypatch, tree, error_status=None):
    client = FakeClient(FakeRepo(tree, error_status))
    monkeypatch.setattr(score, "gh", lambda: client)
    return score.has_contributing_or_template("owner/name"), client


@pytest.mark.parametrize(
    "tree",
    [
        {"": ["README.md", "CONTRIBUTING.md"]},
        {"": ["contributing.rst"]},
        {"": ["ISSUE_TEMPLATE.md"]},
        {"": [".github"], ".github": ["ISSUE_TEMPLATE"]},
        {"": [".github"], ".github": ["CONTRIBUTING.md"]},
    ],
)
def test_contributing_guide_or_issue_template_is_found(monkeypatch, tree):
    found, client = community(monkeypatch, tree)
    assert found is True
    assert client.asked == "owner/name"


@pytest.mark.parametrize(
    "tree",
    [
        {"": ["README.md", "setup.py"]},
        {"": [".github"], ".github": ["workflows"]},
        {"": []},
        {},
    ],
)
def test_nothing_found_means_false(monkeypatch, tree):
    found, _ = community(monkeypatch, tree)
    assert found is False


def test_other_github_errors_are_not_swallowed(monkeypatch):
    with pytest.raises(GithubException):
        community(monkeypatch, {"": []}, error_status=500)


def test_a_bad_repo_name_is_rejected_before_any_request(monkeypatch):
    client = FakeClient(FakeRepo({"": []}))
    monkeypatch.setattr(score, "gh", lambda: client)
    with pytest.raises(ValueError):
        score.has_contributing_or_template("not a repo")
    assert client.asked is None
