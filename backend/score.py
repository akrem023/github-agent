from datetime import datetime, timedelta, timezone

from github import GithubException

from tools import _check_repo_name, gh

MIN_README_WORDS = 150


def has_contributing_or_template(repo: str) -> bool:
    """Looks for a contributing guide or issue template at the root or in .github/."""
    r = gh().get_repo(_check_repo_name(repo))

    def names(path: str) -> list[str]:
        try:
            return [f.name.lower() for f in r.get_contents(path)]
        except GithubException as e:
            if e.status == 404:
                return []
            raise

    def matches(ns: list[str]) -> bool:
        return any(n.startswith(("contributing", "issue_template")) for n in ns)

    root = names("")
    if matches(root):
        return True
    return ".github" in root and matches(names(".github"))


def compute_score(info: dict, readme: dict, has_community: bool) -> dict:
    """100 points across six checks. Same names and points as the mock backend."""
    recent = False
    if info.get("pushed_at"):
        pushed = datetime.fromisoformat(info["pushed_at"])
        recent = pushed >= datetime.now(timezone.utc) - timedelta(days=365)

    checks = [
        {"name": "License present", "max": 20, "passed": bool(info.get("license"))},
        {"name": "README present and 150+ words", "max": 20,
         "passed": readme.get("found", False) and readme.get("word_count", 0) >= MIN_README_WORDS},
        {"name": "Description set", "max": 15, "passed": bool(info.get("description"))},
        {"name": "Topics set", "max": 15, "passed": bool(info.get("topics"))},
        {"name": "Commit in last 12 months", "max": 15, "passed": recent},
        {"name": "Contributing guide or issue template", "max": 15, "passed": has_community},
    ]
    for c in checks:
        c["points"] = c["max"] if c["passed"] else 0

    return {"total": sum(c["points"] for c in checks), "checks": checks}