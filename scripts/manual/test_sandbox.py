import os
from github import Auth, Github

gh = Github(auth=Auth.Token(os.environ["SANDBOX_TOKEN"]))
org = gh.get_organization(os.environ["SANDBOX_ORG"])
print("Org found:", org.login)
print("Repos now:", [r.name for r in org.get_repos()])