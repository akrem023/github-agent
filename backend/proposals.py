"""
Proposal building.

Turns the failed checks of a repository into independent, hashable
proposals. Nothing in this module calls GitHub or the language model: the
output only depends on the arguments, so it can be tested without any
network access.
"""

import hashlib
import json
import re

from licenses import LICENSE_OPTIONS


def sha(text: str) -> str:
    return hashlib.sha256(
        text.encode("utf-8")
    ).hexdigest()


def make_diff_hash(proposal: dict) -> str:
    data = {
        key: value
        for key, value in proposal.items()
        if key != "diff_hash"
    }

    return sha(
        json.dumps(
            data,
            sort_keys=True,
            ensure_ascii=False,
        )
    )


def clean_summary(summary, max_length=350) -> str:
    if not isinstance(summary, str):
        return ""

    summary = " ".join(summary.split())

    if len(summary) > max_length:
        summary = summary[:max_length - 3].rstrip() + "..."

    return summary


# GitHub topics allow only lowercase letters, digits and hyphens, so a few
# language names cannot be turned into a topic by removing characters: "C++"
# and "C#" would both become "c". These are the conventional topics for them.
TOPIC_ALIASES = {
    "c++": "cpp",
    "c#": "csharp",
    "f#": "fsharp",
    "objective-c++": "objective-cpp",
}


def extract_language_topics(languages) -> list[str]:
    """Convert detected repository languages into GitHub topics."""

    topics = []

    if isinstance(languages, dict):
        names = list(languages.keys())

    elif isinstance(languages, list):
        names = []

        for item in languages:
            if isinstance(item, str):
                names.append(item)

            elif isinstance(item, dict):
                name = item.get("name")

                if isinstance(name, str):
                    names.append(name)

    else:
        names = []

    for name in names:
        topic = name.strip().lower().replace(" ", "-")

        topic = TOPIC_ALIASES.get(
            topic,
            "".join(
                char
                for char in topic
                if char.isalnum() or char == "-"
            ),
        )

        topic = topic.strip("-")

        if (
            topic
            and len(topic) <= 50
            and topic not in topics
        ):
            topics.append(topic)

    return topics[:20]


def proposal_response(proposal: dict) -> dict:
    """Return a proposal with its integrity hash."""

    proposal["diff_hash"] = make_diff_hash(proposal)

    return proposal


# -------------------------------------------------------------
# Proposal generation
# -------------------------------------------------------------

# -------------------------------------------------------------
# README proposal
# -------------------------------------------------------------

# Sections a README proposal can add, in order. A section counts as present
# when the README has a heading that contains one of its keywords. The text
# is a placeholder for the owner to fill in, and it is labelled as one.
README_SECTIONS = (
    (
        "Features",
        ("feature",),
        "Document the main features of this project.",
    ),
    (
        "Requirements",
        ("requirement", "prerequisite", "dependenc"),
        "Document the software, tools and dependencies required to run this project.",
    ),
    (
        "Installation",
        ("install", "setup", "set up", "getting started"),
        "Add the installation and configuration instructions for this project.",
    ),
    (
        "Usage",
        ("usage", "example", "quick start", "quickstart", "how to use", "getting started"),
        "Show how to use the project, with commands or screenshots where they help.",
    ),
    (
        "Project Structure",
        ("structure", "layout", "directory"),
        "Explain the purpose of the important directories and files.",
    ),
    (
        "Contributing",
        ("contribut",),
        "Describe how to contribute, or link to CONTRIBUTING.md if the repository has one.",
    ),
    (
        "License",
        ("licen",),
        "State the license of this project.",
    ),
)

TECHNOLOGY_KEYWORDS = ("technolog", "tech stack", "built with", "language")


def readme_headings(markdown: str) -> list[str]:
    """Lowercased headings of a Markdown text, ignoring fenced code."""

    text = re.sub(
        r"^(```|~~~).*?^\1",
        "",
        markdown,
        flags=re.S | re.M,
    )

    atx = re.findall(
        r"^ {0,3}#{1,6}[ \t]+(.+?)[ \t]*#*[ \t]*$",
        text,
        flags=re.M,
    )

    setext = re.findall(
        r"^ {0,3}(\S.*?)[ \t]*\n[ \t]*(?:=+|-{2,})[ \t]*$",
        text,
        flags=re.M,
    )

    return [heading.lower() for heading in atx + setext]


def readme_language_text(languages) -> str:
    """Names of the detected languages, as a comma-separated line."""

    if isinstance(languages, dict):
        names = list(languages.keys())

    elif isinstance(languages, list):
        names = [
            item if isinstance(item, str) else item.get("name", "")
            for item in languages
            if isinstance(item, (str, dict))
        ]

    else:
        names = []

    return ", ".join(str(item) for item in names if item)


def missing_readme_sections(
    existing: str,
    language_text: str,
) -> list[tuple[str, str]]:
    """(heading, body) for each section the README does not have yet."""

    headings = readme_headings(existing)

    def present(keywords) -> bool:
        return any(
            keyword in heading
            for heading in headings
            for keyword in keywords
        )

    sections = []

    if not present(TECHNOLOGY_KEYWORDS):
        sections.append((
            "Technologies",
            language_text
            or "> **TODO:** List the languages and tools this project uses.",
        ))

    for title, keywords, todo in README_SECTIONS:
        if not present(keywords):
            sections.append((title, f"> **TODO:** {todo}"))

    return sections


def build_readme_proposal(
    name: str,
    summary: str,
    languages,
    readme,
) -> dict | None:
    """Propose a README, keeping the one the repository already has.

    A repository without a README gets a new one. A repository with a short
    README keeps its text and gets only the sections it lacks, appended below
    it. Nothing is proposed when the README cannot be read, is too large to
    have been read in full, or is not README.md, because a proposal built on
    a guess could replace text the owner wrote.
    """

    readme = readme if isinstance(readme, dict) else {}

    if not readme.get("readable"):
        return None

    language_text = readme_language_text(languages)
    existing = None

    if readme.get("found"):
        if readme.get("truncated") or readme.get("path") != "README.md":
            return None

        existing = readme.get("text") or ""

    if existing and existing.strip():
        sections = missing_readme_sections(existing, language_text)

        if not sections:
            return None

        file_content = (
            existing.rstrip("\n")
            + "\n\n"
            + "\n\n".join(
                f"## {title}\n\n{body}"
                for title, body in sections
            )
            + "\n"
        )

        description = (
            "The README has fewer than 150 words. Your current text is kept "
            "as it is, and the missing sections are added below it as TODO "
            "placeholders. Review and edit before approval."
        )

        body = (
            "Keeps the existing README text and adds the missing sections "
            "below it as TODO placeholders. Fill them in before merging."
        )

    else:
        overview = summary or f"Documentation for the {name} project."
        sections = [
            (
                "Technologies",
                language_text
                or "> **TODO:** List the languages and tools this project uses.",
            )
        ] + [
            (title, f"> **TODO:** {todo}")
            for title, _, todo in README_SECTIONS
        ]

        file_content = f"# {name}\n\n## Overview\n\n{overview}\n\n" + "\n\n".join(
            f"## {title}\n\n{body}"
            for title, body in sections
        ) + "\n"

        description = (
            "The repository has no README, or its README is empty. Review "
            "and edit the proposed documentation before approval."
        )

        body = (
            "Adds a README based on the available repository analysis. "
            "The sections marked TODO are placeholders to fill in before "
            "merging."
        )

    return {
        "id": "p2",
        "kind": "open_pr",
        "title": "Improve the README",
        "description": description,
        "body": body,
        "file_path": "README.md",
        "file_content": file_content,
        # The file as it is now, so the panel can show what is kept.
        "current_content": existing,
    }


def build_proposals(
    repo: str,
    checks: list[dict],
    analysis: dict | None = None,
) -> list[dict]:
    """
    Generate independent proposals for failed scoring checks.

    Supported executable proposal types:
      - open_pr
      - add_license
      - update_description
      - update_topics
      - create_issue (sandbox only)
    """

    _, name = repo.split("/")

    analysis = analysis or {}

    failed = {
        check["name"]
        for check in checks
        if not check.get("passed", False)
    }

    summary = clean_summary(
        analysis.get("summary", "")
    )

    languages = analysis.get("languages", {})
    language_topics = extract_language_topics(languages)

    proposals = []

    def add_proposal(proposal: dict):
        proposals.append(
            proposal_response(proposal)
        )

    # ---------------------------------------------------------
    # 1. Missing license
    # ---------------------------------------------------------

    if "License present" in failed:
        add_proposal({
            "id": "p1",
            "kind": "add_license",
            "title": "Choose and add an appropriate license",
            "description": (
                "No license was detected. Choose a license, "
                "review its complete official text, and approve it."
            ),
            "body": (
                "Select a license from the available options. "
                "R.E.P.O. will retrieve its official text from GitHub. "
                "Nothing is written until you approve the preview."
            ),
            "file_path": "LICENSE",
            "license_options": [
                {
                    "key": key,
                    **details,
                }
                for key, details in LICENSE_OPTIONS.items()
            ],
        })

    # ---------------------------------------------------------
    # 2. Missing or short README
    # ---------------------------------------------------------

    if "README present and 150+ words" in failed:

        readme_proposal = build_readme_proposal(
            name,
            summary,
            languages,
            analysis.get("readme"),
        )

        if readme_proposal:
            add_proposal(readme_proposal)

    # ---------------------------------------------------------
    # 3. Missing description
    # ---------------------------------------------------------

    if "Description set" in failed:

        suggested_description = summary

        if not suggested_description:
            suggested_description = (
                f"{name}: a software project hosted on GitHub."
            )

        add_proposal({
            "id": "p3",
            "kind": "update_description",
            "title": "Add a repository description",
            "description": (
                "The repository does not have a description. "
                "Review or edit the suggested description."
            ),
            "body": suggested_description,
            "suggested_description": suggested_description,
        })

    # ---------------------------------------------------------
    # 4. Missing topics
    # ---------------------------------------------------------

    if "Topics set" in failed:

        suggested_topics = list(language_topics)

        if not suggested_topics:
            suggested_topics = [
                "software",
                "open-source",
            ]

        add_proposal({
            "id": "p4",
            "kind": "update_topics",
            "title": "Add repository topics",
            "description": (
                "The repository has no detected topics. "
                "Review or edit the suggested topics."
            ),
            "body": (
                "Suggested topics are based on the languages "
                "detected during repository analysis."
            ),
            "suggested_topics": suggested_topics,
        })

    # ---------------------------------------------------------
    # 5. No recent commit
    # ---------------------------------------------------------

    if "Commit in last 12 months" in failed:
        add_proposal({
            "id": "p5",
            "kind": "recommendation",
            "title": "Review repository maintenance activity",
            "description": (
                "No commit was detected in the last 12 months."
            ),
            "body": (
                "Review whether the project is still maintained. "
                "Check outdated dependencies, unresolved issues, "
                "and document the maintenance status if appropriate."
            ),
        })

    # ---------------------------------------------------------
    # 6. Missing contribution guidelines
    # ---------------------------------------------------------

    if "Contributing guide or issue template" in failed:

        contributing_content = f"""# Contributing to {name}

Thank you for considering contributing to this project!

## About the project

{summary if summary else "Review the README to understand the project."}

## Before contributing

- Read the project's README.
- Check existing issues and pull requests.
- Discuss major changes with the maintainers before starting.

## Reporting bugs

When reporting a bug, include:

- A clear description of the problem.
- Steps to reproduce it.
- Expected and actual behavior.
- Relevant logs or screenshots.

## Suggesting features

Explain the proposed feature, why it is useful,
and how it could improve the project.

## Submitting changes

1. Fork the repository.
2. Create a separate branch for your changes.
3. Make focused changes.
4. Test your changes.
5. Submit a pull request explaining what changed.

## Code quality

Follow the existing project conventions and include
appropriate tests or documentation where relevant.

Thank you for contributing!
"""

        add_proposal({
            "id": "p6",
            "kind": "open_pr",
            "title": "Add contribution guidelines",
            "description": (
                "No contributing guide or issue template was detected. "
                "Review and edit the proposed CONTRIBUTING.md."
            ),
            "body": (
                "Adds contribution guidelines based on the "
                "available repository analysis."
            ),
            "file_path": "CONTRIBUTING.md",
            "file_content": contributing_content,
        })

    return proposals
