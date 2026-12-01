"""The README proposal keeps the README that is already there."""

import pytest

import proposals
import server
from approval_support import authed_client
from fake_analysis import analysis_result

# A real but short README: 100 words, with a title and one heading.
SHORT = (
    "# Tinytool\n\n"
    + "Tinytool renders small tables from CSV files for the terminal. "
    + "It was written for a school project and is used every day. " * 3
    + "\n\n## Why\n\nBecause spreadsheets are slow to open.\n"
)


def checks(readme_ok=False):
    return [{"name": "README present and 150+ words", "passed": readme_ok}]


def readme(text=SHORT, **overrides):
    state = {"readable": True, "found": True, "path": "README.md", "text": text, "truncated": False}
    state.update(overrides)
    return state


def p2(analysis_readme, failed=True, languages=None, summary="A table tool."):
    analysis = {
        "summary": summary,
        "languages": languages if languages is not None else {"Python": 100},
        "readme": analysis_readme,
    }
    found = [p for p in proposals.build_proposals("owner/tinytool", checks(not failed), analysis) if p["id"] == "p2"]
    return found[0] if found else None


def headings(text):
    return [line for line in text.splitlines() if line.startswith("#")]


def test_a_missing_readme_gets_a_complete_new_one():
    proposal = p2({"readable": True, "found": False, "path": None, "text": "", "truncated": False})

    assert proposal["current_content"] is None
    assert proposal["file_content"].startswith("# tinytool\n\n## Overview\n\nA table tool.")
    assert "Python" in proposal["file_content"]
    assert "## Installation" in proposal["file_content"]
    assert "> **TODO:**" in proposal["file_content"]


def test_a_short_readme_is_kept_and_only_missing_sections_are_added():
    proposal = p2(readme())

    assert proposal["file_content"].startswith(SHORT.rstrip("\n"))
    assert proposal["current_content"] == SHORT
    assert headings(proposal["file_content"]).count("## Why") == 1
    assert "## Installation" in headings(proposal["file_content"])
    assert "## Overview" not in headings(proposal["file_content"])


def test_sections_the_readme_already_has_are_not_added_again():
    text = SHORT + "\n## Installation\n\npip install tinytool\n\n## Getting Started\n\nRun it.\n\n## License\n\nMIT\n"
    proposal = p2(readme(text))

    added = headings(proposal["file_content"])[len(headings(text)):]
    assert "## Installation" not in added
    assert "## Usage" not in added          # "Getting Started" covers both
    assert "## License" not in added
    assert "## Contributing" in added


def test_a_readme_that_already_has_every_section_gets_no_proposal():
    text = "# T\n\n" + "".join(
        f"## {title}\n\ntext\n\n"
        for title in ["Technologies", "Features", "Requirements", "Installation",
                      "Usage", "Project Structure", "Contributing", "License"]
    )
    assert p2(readme(text)) is None


def test_headings_inside_code_blocks_do_not_count():
    text = "# T\n\nExample:\n\n```md\n## Installation\n## Usage\n```\n"
    proposal = p2(readme(text))

    assert "## Installation" in headings(proposal["file_content"])
    assert "## Usage" in headings(proposal["file_content"])


def test_underlined_headings_count():
    text = "T\n=\n\nInstallation\n------------\n\npip install t\n"
    proposal = p2(readme(text))

    assert "## Installation" not in headings(proposal["file_content"])


@pytest.mark.parametrize(
    "state",
    [
        {"readable": False, "found": False, "path": None, "text": "", "truncated": False},
        readme(truncated=True),
        readme(path="README.rst"),
        readme(path="readme.md"),
        None,
        {},
    ],
    ids=["unreadable", "truncated", "rst", "lowercase-name", "no-readme-info", "empty-info"],
)
def test_no_proposal_when_the_existing_readme_cannot_be_safely_extended(state):
    assert p2(state) is None


def test_an_empty_readme_file_is_replaced_by_a_new_one():
    proposal = p2(readme(""))

    assert proposal["current_content"] == ""
    assert proposal["file_content"].startswith("# tinytool\n\n## Overview")


def test_nothing_is_proposed_when_the_readme_check_passes():
    assert p2(readme(), failed=False) is None


def test_the_proposal_and_its_hash_cover_the_current_content():
    first = p2(readme())
    second = p2(readme(SHORT + "\nOne more line.\n"))

    assert first["diff_hash"] != second["diff_hash"]


def test_analyze_returns_the_current_file_with_the_proposal(monkeypatch):
    result = analysis_result()
    result["score"] = {"total": 0, "checks": checks(), "explanation": ""}
    result["readme"] = readme()
    monkeypatch.setattr(server, "run_agent", lambda repo: result)
    monkeypatch.setattr(server.tools, "is_owned_repo", lambda repo: False)

    body = authed_client().post("/analyze", json={"repo": "owner/tinytool"}).json()
    proposal = next(p for p in body["proposals"] if p["id"] == "p2")

    assert proposal["current_content"] == SHORT
    assert proposal["file_content"].startswith(SHORT.rstrip("\n"))
