"""Input validation and small pure helpers."""

import pytest

import proposals
import server
import tools


# ---- tools._check_repo_name ----


@pytest.mark.parametrize(
    "name, expected",
    [
        ("psf/requests", "psf/requests"),
        ("  psf/requests  ", "psf/requests"),
        ("a/b", "a/b"),
        ("My-Org/some_repo.js", "My-Org/some_repo.js"),
    ],
)
def test_valid_repo_names_are_accepted(name, expected):
    assert tools._check_repo_name(name) == expected


@pytest.mark.parametrize(
    "name",
    [
        "",
        "psf",
        "psf/",
        "/requests",
        "a/b/c",
        "a b/c",
        "a/b c",
        "a/b?x=1",
        "a/b#frag",
        "a/b\nc",
        "https://github.com/a/b",
        None,
        5,
        ["a", "b"],
    ],
)
def test_malformed_repo_names_are_rejected(name):
    with pytest.raises(ValueError):
        tools._check_repo_name(name)


# ---- tools._validate_pr ----


def valid_pr(**overrides):
    args = {"title": "Add a README", "file_path": "README.md", "file_content": "# Hello\n"}
    args.update(overrides)
    return args


@pytest.mark.parametrize("path", ["LICENSE", "README.md", "CONTRIBUTING.md"])
def test_only_the_three_approved_files_can_be_written(path):
    tools._validate_pr(**valid_pr(file_path=path))


@pytest.mark.parametrize(
    "path",
    [
        "readme.md",
        "../README.md",
        ".github/workflows/ci.yml",
        "src/app.py",
        "README.md ",
        "",
        None,
        3,
    ],
)
def test_any_other_path_is_refused(path):
    with pytest.raises(ValueError):
        tools._validate_pr(**valid_pr(file_path=path))


@pytest.mark.parametrize("title", ["", "   ", "x" * 257, None, 7])
def test_bad_titles_are_refused(title):
    with pytest.raises(ValueError):
        tools._validate_pr(**valid_pr(title=title))


def test_a_title_of_256_characters_is_accepted():
    tools._validate_pr(**valid_pr(title="x" * 256))


@pytest.mark.parametrize("content", ["", "   \n\t", None, 12])
def test_empty_or_non_text_content_is_refused(content):
    with pytest.raises(ValueError):
        tools._validate_pr(**valid_pr(file_content=content))


def test_content_size_limit_is_enforced():
    limit = tools.MAX_PR_FILE_CHARS
    tools._validate_pr(**valid_pr(file_content="x" * limit))
    with pytest.raises(ValueError):
        tools._validate_pr(**valid_pr(file_content="x" * (limit + 1)))


# ---- server helpers ----


def test_clean_summary_collapses_whitespace():
    assert proposals.clean_summary("  a \n\n b\t c ") == "a b c"


def test_clean_summary_truncates_with_an_ellipsis():
    out = proposals.clean_summary("word " * 200)
    assert len(out) <= 350
    assert out.endswith("...")


def test_clean_summary_of_something_that_is_not_text_is_empty():
    assert proposals.clean_summary(None) == ""
    assert proposals.clean_summary(42) == ""


def test_short_summary_is_unchanged():
    assert proposals.clean_summary("Short.") == "Short."


def test_language_topics_from_a_dict():
    topics = proposals.extract_language_topics({"Python": 90, "Jupyter Notebook": 10})
    assert topics == ["python", "jupyter-notebook"]


def test_language_topics_from_a_list_of_names_and_objects():
    topics = proposals.extract_language_topics(["Go", {"name": "Rust"}, {"other": 1}, 5])
    assert topics == ["go", "rust"]


def test_language_topics_are_unique_and_capped_at_20():
    names = [f"Lang{i}" for i in range(30)] + ["Lang0", "lang1"]
    topics = proposals.extract_language_topics(names)
    assert len(topics) == 20
    assert len(set(topics)) == 20


@pytest.mark.parametrize("value", [None, "Python", 3, {}])
def test_language_topics_from_unexpected_input_are_empty(value):
    assert proposals.extract_language_topics(value) == []


def test_sha_is_sha256_hex():
    assert proposals.sha("abc") == (
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    )


def test_diff_hash_ignores_the_hash_field_and_key_order():
    a = {"id": "p1", "kind": "open_pr", "title": "t"}
    b = {"title": "t", "kind": "open_pr", "id": "p1", "diff_hash": "stale"}
    assert proposals.make_diff_hash(a) == proposals.make_diff_hash(b)


def test_diff_hash_changes_when_any_field_changes():
    base = {"id": "p1", "kind": "open_pr", "file_content": "one"}
    changed = {**base, "file_content": "two"}
    assert proposals.make_diff_hash(base) != proposals.make_diff_hash(changed)


def test_proposal_response_adds_a_verifiable_hash():
    proposal = proposals.proposal_response({"id": "p1", "kind": "open_pr"})
    assert proposal["diff_hash"] == proposals.make_diff_hash(proposal)


@pytest.mark.parametrize(
    "repo, allowed",
    [
        ("{org}/no-license", True),
        ("{org}/perfect-repo", True),
        ("{ORG}/NO-LICENSE", True),
        ("{org}/some-other-repo", False),
        ("someone-else/no-license", False),
        ("no-license", False),
        ("{org}/no-license/extra", False),
    ],
)
def test_only_the_seven_sandbox_repositories_are_allowed(repo, allowed):
    org = server.SANDBOX_ORG
    repo = repo.format(org=org, ORG=org.upper())
    assert server.is_allowed_repo(repo) is allowed


def test_shield_warnings_are_formatted_for_the_extension():
    shield_result = {
        "flagged": True,
        "findings": [
            {"source": "read_readme", "rule": "role_hijack", "excerpt": " you are now X "},
            {"source": "read_readme", "rule": "zero_width_characters", "excerpt": ""},
        ],
    }
    out = server.shield_for_extension(shield_result)
    assert out["flagged"] is True
    assert out["warnings"] == [
        'read_readme: role_hijack ("you are now X")',
        "read_readme: zero_width_characters",
    ]


def test_shield_warnings_for_a_clean_run_are_empty():
    assert server.shield_for_extension({}) == {"flagged": False, "warnings": []}
