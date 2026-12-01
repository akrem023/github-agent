import agent

run = agent.Run("psf/requests")
print("Other repo  ->", run.run_tool("read_readme", {"repo": "octocat/Hello-World"}))
print("Unknown tool->", run.run_tool("create_issue", {"repo": "psf/requests"}))
print("Same repo   ->", list(run.run_tool("read_readme", {"repo": "psf/requests"}).keys()))