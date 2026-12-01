import json
import agent

print("=== Normal run ===")
r = agent.run_agent("psf/requests")
print("Summary:", r["summary"])
print("License:", r["license"])
print("Score:", r["score"]["total"], "-", r["score"]["explanation"])
print("Usage:", r["usage"])

print("\n=== Limit test (max 3 calls) ===")
agent.MAX_CALLS = 3
r2 = agent.run_agent("psf/requests")
print(json.dumps(r2, indent=2))