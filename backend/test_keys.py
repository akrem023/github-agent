import os
from openai import OpenAI
from github import Github, Auth

# Test OpenAI: list models so we see which ones your key can use
client = OpenAI()
models = sorted(m.id for m in client.models.list())
print("OpenAI OK. Some models available to you:")
print("\n".join(models[:40]))

# Test GitHub: read a public repo
gh = Github(auth=Auth.Token(os.environ["GITHUB_TOKEN"]))
repo = gh.get_repo("psf/requests")
print("\nGitHub OK:", repo.full_name, "| license:", repo.license.name if repo.license else None)