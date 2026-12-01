import json
from tools import get_repo_info, read_readme
from score import compute_score, has_contributing_or_template

for repo in ["psf/requests", "octocat/Hello-World"]:
    info = get_repo_info(repo)
    readme = read_readme(repo)
    community = has_contributing_or_template(repo)
    score = compute_score(info, readme, community)
    print(repo, "->", score["total"], "/ 100")
    for c in score["checks"]:
        print("  ", "OK  " if c["passed"] else "FAIL", c["name"], f'({c["points"]}/{c["max"]})')
    print("  languages:", list(info["languages"].keys()))