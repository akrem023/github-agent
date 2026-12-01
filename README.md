# R.E.P.O. browser extension

Adds a **R.E.P.O.** button on every GitHub repository page. Clicking it opens a side panel with the summary, license explanation, languages, health score, shield warnings and proposed changes (diffs). Each change has an Approve button, and each write has an Undo.

```
extension/   Chrome extension (Manifest V3)
backend/     Mock API with the same contract the real agent must expose
```

## Run it

```bash
cd backend
pip install -r requirements.txt
uvicorn server:app --reload --port 8000
```

Then in Chrome open `chrome://extensions`, turn on Developer mode, click **Load unpacked** and pick the `extension/` folder. Open any GitHub repo and the button sits next to Watch / Fork / Star (or floats bottom-right if GitHub changed its markup).

Try these with the mock:
- any public repo: read-only, Approve is disabled
- `github.com/repo-sandbox/<anything>`: Approve and Undo work (set `SANDBOX_ORG` to your real test org)
- a sandbox repo name containing `inject`: the shield banner shows

## How it fits together

```
github.com page ──(content.js: button + panel)──► background.js ──HTTP──► backend (FastAPI) ──► agent
```

The content script never calls the backend directly. GitHub's page blocks cross-origin calls to localhost, so the service worker makes them.

## API contract (for the agent side)

`POST /analyze` with `{ "repo": "owner/name" }` returns

```json
{
  "run_id": "…",
  "can_write": false,
  "summary": "…",
  "license": { "name": "MIT" | null, "explanation": "…" },
  "languages": { "Python": 48210 },
  "score": { "total": 30, "explanation": "…",
             "checks": [{ "name": "…", "points": 0, "max": 20, "passed": false }] },
  "shield": { "flagged": true, "warnings": ["…"] },
  "proposals": [{ "id": "p1", "kind": "open_pr" | "create_issue", "title": "…",
                  "description": "…", "diff": "unified diff", "body": "issue text",
                  "diff_hash": "sha256 of diff or body" }]
}
```

`POST /approve` with `{ run_id, proposal_id, diff_hash }` returns `{ action_id, url, already_done }`.
Errors: 403 outside sandbox, 409 if the hash does not match what was shown.

`POST /undo` with `{ action_id }` returns `{ note }`.

Errors use FastAPI's `{ "detail": "message" }`. The panel shows the message as is.

## Safety notes

- The approval gate lives in the backend. The extension only asks. A modified extension cannot skip approval.
- Approval carries the `diff_hash` of what was on screen, so the backend refuses a change that differs.
- All backend text renders with `textContent`. A README with HTML or script inside cannot run in the panel.
- The panel lives in a Shadow DOM so GitHub's CSS and the extension's CSS do not collide.

## Using a deployed backend

Add its origin to `host_permissions` in `manifest.json`, reload the extension, then set the URL in the extension's Options page.
