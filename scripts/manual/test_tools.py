import json
from tools import get_repo_info, read_readme, read_dependencies

repo = "psf/requests"
print(json.dumps(get_repo_info(repo), indent=2))

readme = read_readme(repo)
print("README found:", readme["found"], "| words:", readme["word_count"], "| truncated:", readme["truncated"])

deps = read_dependencies(repo)
print("Dependency files:", [f["name"] for f in deps["files"]])