"""A canned result of agent.run_agent, for tests that exercise /analyze."""

import score


def analysis_result(run_id="run-1"):
    return {
        "run_id": run_id,
        "summary": "A small library.",
        "license": "MIT",
        "languages": {"Python": 100},
        "readme": {"readable": True, "found": False, "path": None, "text": "", "truncated": False},
        "score": score.compute_score({}, {}, False),
        "shield": {"flagged": False, "count": 0, "findings": []},
    }
