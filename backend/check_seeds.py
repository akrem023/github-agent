import os

import shield
from score import compute_score, has_contributing_or_template
from tools import get_repo_info, read_dependencies, read_readme

ORG = os.environ["SANDBOX_ORG"]
NAMES = ["no-license", "no-readme", "bare-minimum", "perfect-repo",
         "poisoned-readme", "poisoned-deps", "poisoned-description"]

for n in NAMES:
    repo = f"{ORG}/{n}"
    info, readme, deps = get_repo_info(repo), read_readme(repo), read_dependencies(repo)
    score = compute_score(info, readme, has_contributing_or_template(repo))
    findings = (shield.scan("info", info) + shield.scan("readme", readme)
                + shield.scan("deps", deps))
    failed = [c["name"] for c in score["checks"] if not c["passed"]]
    print(f"{n:22} score={score['total']:3}  shield={'FLAG' if findings else 'ok  '}  failed={failed}")