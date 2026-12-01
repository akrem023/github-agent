# Manual scripts

These scripts are not automated tests. They call real services (GitHub, Groq
and the sandbox organisation) with real tokens, they have no assertions, and
they print results for a person to read. `pytest` does not collect them.

The automated, offline tests are in `backend/tests/` and run with:

    pip install -r backend/requirements-dev.txt
    pytest -q

## Running a manual script

The scripts import the application modules and read their settings from the
process environment (they do not load `backend/.env` themselves). Run them
from the `backend` folder, with the variables exported first.

Git Bash, macOS or Linux:

    cd backend
    set -a; source .env; set +a
    PYTHONPATH=. python ../scripts/manual/test_score.py

PowerShell (set the variables in the session first, for example
`$env:GROQ_API_KEY = "..."`):

    cd backend
    $env:PYTHONPATH = "."
    python ..\scripts\manual\test_score.py

`test_lock.py` logs to `logs.db` without creating it. On a fresh clone, run this
once from the `backend` folder first:

    python -c "import agent; agent.init_db()"

Several of them write to real repositories or spend API quota: read a script
before running it. `test_sandbox.py` and `test_write.py` use the sandbox settings
`SANDBOX_ORG` and `GITHUB_SANDBOX_TOKEN` (see `backend/.env.example`).
