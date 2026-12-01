import os
from github import Auth, Github, GithubException

gh = Github(auth=Auth.Token(os.environ["GITHUB_TOKEN"]))
org = os.environ["SANDBOX_ORG"]

repo = gh.get_repo(f"{org}/no-license")

branch = "repo-agent-permission-test"

try:
    sha = repo.get_branch(repo.default_branch).commit.sha

    try:
        repo.get_git_ref(f"heads/{branch}")
        print("Test branch already exists. Stopping safely.")
    except GithubException as e:
        if e.status != 404:
            raise

        ref = repo.create_git_ref(
            ref=f"refs/heads/{branch}",
            sha=sha
        )

        print("SUCCESS: GitHub branch creation works.")

        ref.delete()
        print("SUCCESS: Temporary branch deleted.")

except GithubException as e:
    print(f"GitHub error: {e.status}")
    print(e.data)
