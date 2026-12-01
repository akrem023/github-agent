from github import Auth, Github

import config

gh = Github(auth=Auth.Token(config.sandbox_token()))
org = gh.get_organization(config.sandbox_org())
print("Org found:", org.login)
print("Repos now:", [r.name for r in org.get_repos()])