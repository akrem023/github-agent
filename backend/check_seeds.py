import sys

import config
import shield
from score import compute_score, has_contributing_or_template
from tools import get_repo_info, read_dependencies, read_readme

ORG = config.sandbox_org()
if not ORG:
    sys.exit("SANDBOX_ORG is not set.")
NAMES = config.SANDBOX_REPO_NAMES

for n in NAMES:
    repo = f"{ORG}/{n}"
    info, readme, deps = get_repo_info(repo), read_readme(repo), read_dependencies(repo)
    score = compute_score(info, readme, has_contributing_or_template(repo))
    findings = (shield.scan("info", info) + shield.scan("readme", readme)
                + shield.scan("deps", deps))
    failed = [c["name"] for c in score["checks"] if not c["passed"]]
    print(f"{n:22} score={score['total']:3}  shield={'FLAG' if findings else 'ok  '}  failed={failed}")