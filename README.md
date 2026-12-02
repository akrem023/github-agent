# R.E.P.O. — Read. Explain. Propose. Operate.

A Chrome extension and a small Python backend. On any GitHub repository page it adds a **R.E.P.O.** button. The button opens a side panel that explains the repository (summary, license, languages, a health score), warns about hidden instructions in the repository's text, and proposes concrete fixes. **Nothing is written to GitHub until you press Approve on one proposal**, and every write can be undone from the panel.

```
extension/   Chrome extension (Manifest V3): the button and the panel
backend/     FastAPI service: the analysis, the proposals and the approval gate
scripts/     Manual scripts that use real services (see scripts/manual/README.md)
```

## How it works

```
github.com page ──(content.js: button + panel)──► background.js ──HTTP──► backend (FastAPI) ──► Groq (LLM)
                                                                                 └──────────► GitHub API
```

1. **Read.** The backend reads the repository through the GitHub API: its metadata, the README and the dependency files.
2. **Explain.** A language model (through Groq) writes the summary and the license explanation. The health score is **not** computed by the model: it is six fixed checks (license, a README of at least 150 words, description, topics, a commit in the last 12 months, a contributing guide or issue template).
3. **Propose.** Each failed check becomes one independent proposal: improve the README, add a license, add a description, add topics, add a contributing guide, or (for a repository with no recent commit) a recommendation that has no action.
4. **Operate.** You review a proposal, edit it if you want, and approve it. The backend then performs exactly that one write.

The content script never calls the backend itself, because GitHub's page blocks cross-origin requests to localhost. The extension's service worker (`background.js`) makes the calls.

## Architecture

![R.E.P.O. agent architecture: you use the Chrome extension, which calls the FastAPI backend; inside it an agent with three read-only tools reads GitHub, its output becomes proposals, and an approval gate lets exactly one write through to the write target](docs/architecture.png)

The diagram shows the agent inside the backend. The model has only three read-only tools (`get_repo_info`, `read_readme` and `read_dependencies`) and no write tool. The proposals come out of the analysis, you approve one, and the approval gate lets exactly that one write through. The Shield, the health score and the SQLite memory support the agent.

## What it can write

What happens when you approve depends on whose repository it is.

| Repository | A file (README, CONTRIBUTING, LICENSE) | Description and topics |
|---|---|---|
| A **sandbox** repository (see below) | A branch and a pull request in that repository | Changed directly in that repository |
| A repository **owned by your account** (the account of `GITHUB_CONTRIBUTION_TOKEN`) | A branch and a pull request in that repository | Changed directly in that repository |
| **Anyone else's** public repository | Your fork is created if needed, and a pull request is opened from it to the original | Changed **on your fork only**, never on the original |
| Any repository, but no `GITHUB_CONTRIBUTION_TOKEN` is set | Read-only | Read-only |

Only three files can ever be written: `README.md`, `CONTRIBUTING.md` and `LICENSE`. Branches created by R.E.P.O. are named `repo-agent/…`. Undo closes the pull request and deletes its branch, or puts the previous description or topics back.

If the repository's text contains something that looks like an instruction to an AI (the **Shield**), the panel shows the warnings and **all writes for that analysis are blocked**.

## Set it up

You need Python 3.12 or newer, Chrome, a [Groq](https://console.groq.com) API key and a GitHub token.

### 1. Install the backend

From the root of the repository.

Git Bash, macOS or Linux:

```bash
python -m venv venv
source venv/Scripts/activate        # on macOS or Linux: source venv/bin/activate
pip install -r backend/requirements.txt
```

PowerShell:

```powershell
python -m venv venv
venv\Scripts\Activate.ps1
pip install -r backend/requirements.txt
```

### 2. Configure it

```bash
cp backend/.env.example backend/.env
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Open `backend/.env` and fill in:

- `GROQ_API_KEY`: your Groq key.
- `GITHUB_TOKEN`: a GitHub token that can read public repositories (no special scopes are needed).
- `REPO_API_TOKEN`: the random value printed by the second command. It is the shared secret between the extension and the backend. Keep it private.

`backend/.env` is ignored by git. Never commit it.

To approve changes, also set `GITHUB_CONTRIBUTION_TOKEN`: a token for the account that will own the forks and pull requests. It must be allowed to fork, open pull requests and edit repository settings (for a classic token, the `public_repo` scope). Without it everything is read-only.

### 3. Start the backend

```bash
cd backend
uvicorn server:app --port 8000
```

Run it as **one process**, as shown. The request limits and the write lock live in the process, so do not start it with several workers. If `REPO_API_TOKEN` or `GROQ_API_KEY` is missing, the backend stops at startup and says so.

### 4. Load the extension

1. In Chrome open `chrome://extensions` and turn on **Developer mode**.
2. Click **Load unpacked** and choose the `extension/` folder.
3. Open the extension's **Options** page. Leave the backend URL as `http://localhost:8000` and paste the value of `REPO_API_TOKEN` into **Access token**. Click **Save**.

### 5. Try it

Open any public repository on GitHub and click the **R.E.P.O.** button (next to Watch / Fork / Star, or floating at the bottom right if GitHub changed its page). The panel shows the analysis and the proposals. An analysis takes several seconds because the model is called a few times.

For a file proposal the panel shows the current file read-only above the proposed one, which you can edit. A README proposal keeps your existing README text and adds only the missing sections. For a license, you choose the license and the copyright holder, preview the complete official text, and only then can you approve. The text comes from GitHub's license API, never from the model.

## A sandbox to practise in (optional)

The sandbox is a GitHub **organisation of your own** with seven demo repositories (one without a license, one without a README, three with a prompt-injection attempt hidden in the README, the dependency file or the description, and so on). R.E.P.O. may write to those repositories, and only to those, so you can try approvals and Undo without touching anything real.

1. Create an organisation on GitHub and a token with write access to it.
2. In `backend/.env` set `SANDBOX_ORG` (the organisation's name) and `GITHUB_SANDBOX_TOKEN`.
3. From `backend/`, run `python seed_sandbox.py`. It asks you to type the organisation name first, then creates the seven repositories. It deletes and recreates only those seven.
4. Restart the backend, open one of them (for example `your-org/no-license`) and analyze it.

Without `SANDBOX_ORG`, no repository is treated as a sandbox repository, and the backend prints a warning about it at startup. That warning is normal if you do not use the sandbox.

## Configuration

All settings are environment variables, read from `backend/.env` or the environment. `backend/.env.example` documents each one.

| Variable | Needed for | Meaning |
|---|---|---|
| `GROQ_API_KEY` | Always | Key for the language model |
| `GITHUB_TOKEN` | Always | Read-only access to public repositories |
| `REPO_API_TOKEN` | Always | Shared secret; the extension sends it in the `X-Repo-Token` header |
| `GITHUB_CONTRIBUTION_TOKEN` | Approving changes | The account that owns forks and pull requests; it also decides which repositories count as "yours" |
| `SANDBOX_ORG`, `GITHUB_SANDBOX_TOKEN` | The sandbox | The organisation of demo repositories and a token that can write to it (`SANDBOX_TOKEN` is the older name and still works) |
| `REPO_MODEL` | Optional | Model name. Default `openai/gpt-oss-20b` |
| `REPO_DB_PATH` | Optional | SQLite file for the event log and the approval state. Default `backend/logs.db` |

## API

All endpoints are `POST`, take and return JSON, and need the `X-Repo-Token` header. Errors use FastAPI's `{ "detail": "message" }`, and the panel shows the message as is.

**`POST /analyze`** `{ "repo": "owner/name" }` returns the analysis:

```json
{
  "run_id": "…", "repo": "owner/name",
  "external": true, "owned": false,
  "can_write": true, "writes_blocked": false, "read_only_reason": null,
  "summary": "…",
  "license": { "name": "MIT", "explanation": "…" },
  "languages": { "Python": 48210 },
  "score": { "total": 30, "explanation": "…",
             "checks": [{ "name": "…", "points": 0, "max": 20, "passed": false }] },
  "shield": { "flagged": false, "warnings": [] },
  "proposals": [{ "id": "p1", "kind": "open_pr", "title": "…", "description": "…",
                  "file_path": "README.md", "file_content": "…", "current_content": "…",
                  "body": "pull request text", "diff_hash": "sha256 of the proposal" }]
}
```

`kind` is one of `open_pr`, `add_license`, `update_description`, `update_topics` or `recommendation` (no action). Metadata proposals carry `suggested_description` or `suggested_topics`; a license proposal carries `license_options`.

**`POST /license-preview`** `{ run_id, proposal_id, license_key, copyright_holder, year }` returns the complete official license text with its `content_hash`.

**`POST /approve`** `{ run_id, proposal_id, diff_hash, … }` performs one proposal. Add `file_content` for a file you edited, `description` or `topics` for metadata, and `license_key` plus the previewed `file_content` for a license. It returns `{ action_id, kind, url, number, already_done, … }`. Sending the same approval twice does not write twice (`already_done: true`).

**`POST /undo`** `{ action_id }` reverses an action and returns `{ note }`.

Common errors: `401` wrong or missing token, `403` writes blocked (Shield, or a repository you cannot write to), `404` unknown run (expired, or never created), `409` the proposal changed or the repository's ownership changed since the analysis, `429` too many requests (analysis allows 10 per minute), `502` GitHub or the model failed (the backend log has the details).

## Safety

- The approval gate lives in the backend. The extension only asks, so a modified extension cannot skip it.
- Approval carries the `diff_hash` of what was on screen. The backend refuses a change that differs, and checks again who owns the repository before it writes.
- Text from a repository is treated as data. The model has only three read tools and no write tool. The Shield scans the repository text and the model's output, and a flag blocks every write.
- Writes are limited to three file paths, to the sandbox, to your own repositories and to your own forks.
- Every endpoint requires the shared secret, and the backend accepts browser requests only from Chrome extensions.
- The panel renders all backend text with `textContent`, so HTML or script inside a README cannot run, and it lives in a Shadow DOM so GitHub's styles and the extension's do not collide.
- The access token is kept in the extension's local storage on your machine (it is not synced to other browsers) and is sent only to the backend URL you set.

## Things to know

- An analysis expires after 24 hours. After that, analyze the repository again before approving.
- Approvals and undo records are saved in the SQLite file, so Undo still works after the backend restarts.
- The backend serves one person. The limits and the write lock are per process.
- To use a backend that is not on localhost, add its origin to `host_permissions` in `extension/manifest.json`, reload the extension, and set the URL on the Options page. Use HTTPS for any remote host.
- If the panel says the backend refused the access token, the value on the Options page differs from `REPO_API_TOKEN` in `backend/.env`.

## Tests

The automated suite is offline: no network and no real tokens.

```bash
pip install -r backend/requirements-dev.txt
pytest -q
```

It runs in GitHub Actions on every pull request. The scripts in `scripts/manual/` call real services and are explained in `scripts/manual/README.md`.

## License

This repository does not have a license yet. Until its owners choose one, others have no stated right to use or change the code.
