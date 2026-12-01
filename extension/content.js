
(() => {
  const BTN_ID = "repo-agent-btn";
  const HOST_ID = "repo-agent-panel-host";
  const MAX_FILE_CHARS = 50000;

  const RESERVED = new Set([
    "settings", "orgs", "organizations", "marketplace", "explore",
    "notifications", "pulls", "issues", "new", "login", "logout",
    "join", "search", "topics", "trending", "collections", "sponsors",
    "features", "about", "pricing", "codespaces", "dashboard",
    "account", "apps", "enterprise", "security", "site", "readme",
    "users", "copilot", "stars", "watching", "events"
  ]);

  // -----------------------------------------------------------
  // Helpers
  // -----------------------------------------------------------

  function currentRepo() {
    const parts = location.pathname.split("/").filter(Boolean);
    if (parts.length < 2) return null;

    const [owner, name] = parts;

    if (RESERVED.has(owner.toLowerCase())) return null;
    if (!/^[A-Za-z0-9-]+$/.test(owner)) return null;
    if (!/^[A-Za-z0-9._-]+$/.test(name)) return null;

    return `${owner}/${name.replace(/\.git$/, "")}`;
  }

  function el(tag, opts = {}, children = []) {
    const node = document.createElement(tag);

    if (opts.cls) node.className = opts.cls;
    if (opts.text != null) node.textContent = String(opts.text);

    if (opts.attrs) {
      for (const [key, value] of Object.entries(opts.attrs)) {
        node.setAttribute(key, value);
      }
    }

    if (opts.on) {
      for (const [event, callback] of Object.entries(opts.on)) {
        node.addEventListener(event, callback);
      }
    }

    for (const child of children) {
      if (child) node.appendChild(child);
    }

    return node;
  }

  function api(path, body) {
    return new Promise((resolve) => {
      try {
        chrome.runtime.sendMessage(
          { type: "repo-api", path, body },
          (response) => {
            if (chrome.runtime.lastError) {
              resolve({
                ok: false,
                error: chrome.runtime.lastError.message
              });
            } else {
              resolve(response || {
                ok: false,
                error: "Empty response"
              });
            }
          }
        );
      } catch (_) {
        resolve({
          ok: false,
          error: "Extension was reloaded. Refresh this page."
        });
      }
    });
  }

  function apiError(response) {
    return (
      response?.error ||
      response?.data?.detail ||
      response?.data?.error ||
      "The operation failed."
    );
  }

  function isExecutable(kind) {
    return [
      "open_pr",
      "add_license",
      "update_description",
      "update_topics",
      "create_issue"
    ].includes(kind);
  }

  function getActionLabel(kind) {
    switch (kind) {
      case "open_pr":
        return "FILE CHANGE · PULL REQUEST";
      case "add_license":
        return "ADD LICENSE · PULL REQUEST";
      case "update_description":
        return "REPOSITORY DESCRIPTION";
      case "update_topics":
        return "REPOSITORY TOPICS";
      case "create_issue":
        return "CREATE ISSUE";
      default:
        return "RECOMMENDATION";
    }
  }

  function getLicenseOptionName(option, key) {
    if (typeof option === "string") return option;
    return option?.name || option?.title || key;
  }

  // Normalize backend license options to the exact IDs expected
  // by server.py.
  function getLicenseOptionKey(option, key) {
    const rawKey =
      option?.key ||
      option?.id ||
      option?.spdx_id ||
      option?.value ||
      key;

    const normalized = String(rawKey)
      .toLowerCase()
      .trim()
      .replace(/_/g, "-");

    const aliases = {
      "mit": "mit",
      "mit license": "mit",

      "apache-2.0": "apache-2.0",
      "apache 2.0": "apache-2.0",
      "apache license 2.0": "apache-2.0",
      "apache license, version 2.0": "apache-2.0",

      "gpl-3.0": "gpl-3.0",
      "gpl-3.0-only": "gpl-3.0",
      "gpl 3.0": "gpl-3.0",
      "gnu general public license v3.0": "gpl-3.0",
      "gnu general public license version 3": "gpl-3.0",

      "agpl-3.0": "agpl-3.0",
      "agpl-3.0-only": "agpl-3.0",
      "agpl 3.0": "agpl-3.0",
      "gnu affero general public license v3.0": "agpl-3.0",
      "gnu affero general public license version 3": "agpl-3.0",

      "mpl-2.0": "mpl-2.0",
      "mpl 2.0": "mpl-2.0",
      "mozilla public license 2.0": "mpl-2.0"
    };

    return aliases[normalized] || normalized;
  }

  // -----------------------------------------------------------
  // GitHub button
  // -----------------------------------------------------------

  function makeButton() {
    const button = el("button", {
      cls: "btn btn-sm",
      text: "R.E.P.O.",
      attrs: {
        id: BTN_ID,
        type: "button",
        title: "Analyze this repository and propose improvements"
      },
      on: { click: openPanel }
    });

    button.style.fontWeight = "600";
    return button;
  }

  function findByLabel(regex) {
    for (const node of document.querySelectorAll("a, button, summary")) {
      if (node.id === BTN_ID || node.closest(`#${HOST_ID}`)) continue;

      const label = (node.textContent || "").trim();
      if (regex.test(label)) return node;
    }

    return null;
  }

  function findForkSlot() {
    const fork =
      document.querySelector(
        '#fork-button, a[href$="/fork"], [data-testid*="fork" i]'
      ) ||
      findByLabel(/^Fork\b/);

    if (!fork) return null;

    const star =
      document.querySelector(
        'form[action$="/star"], form[action$="/unstar"], [data-testid*="star-button" i]'
      ) ||
      findByLabel(/^(Star|Starred|Unstar)\b/) ||
      findByLabel(/^(Watch|Unwatch)\b/);

    let slot = fork;

    while (slot.parentElement && slot.parentElement !== document.body) {
      if (
        star &&
        slot.parentElement.contains(star) &&
        !slot.contains(star)
      ) {
        return slot;
      }

      slot = slot.parentElement;
    }

    return fork.closest("li");
  }

  function injectButton() {
    const repo = currentRepo();
    const existing = document.getElementById(BTN_ID);

    if (!repo) {
      if (existing) existing.remove();
      return;
    }

    const slot = findForkSlot();

    if (existing) {
      if (slot && existing.classList.contains("repo-agent-floating")) {
        existing.remove();
      } else {
        return;
      }
    }

    const button = makeButton();

    if (slot) {
      const wrapper = el(
        slot.tagName === "LI" ? "li" : "div",
        {},
        [button]
      );

      if (slot.tagName !== "LI") {
        wrapper.style.display = "flex";
      }

      slot.after(wrapper);
    } else {
      button.classList.add("repo-agent-floating");

      Object.assign(button.style, {
        position: "fixed",
        right: "20px",
        bottom: "20px",
        zIndex: "2147483646",
        padding: "8px 14px",
        borderRadius: "20px",
        boxShadow: "0 2px 8px rgba(0,0,0,.25)"
      });

      document.body.appendChild(button);
    }
  }

  // -----------------------------------------------------------
  // Panel styling
  // -----------------------------------------------------------

  const PANEL_CSS = `
    :host { all: initial; }

    .panel {
      position: fixed;
      top: 0;
      right: 0;
      height: 100vh;
      width: 460px;
      max-width: 100vw;
      background: #fff;
      color: #1f2328;
      border-left: 1px solid #d0d7de;
      box-shadow: -4px 0 16px rgba(0,0,0,.12);
      z-index: 2147483647;
      font: 14px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI",
        Helvetica, Arial, sans-serif;
      display: flex;
      flex-direction: column;
    }

    @media (prefers-color-scheme: dark) {
      .panel {
        background: #0d1117;
        color: #e6edf3;
        border-color: #30363d;
      }
      .card { border-color: #30363d !important; }
      pre { background: #161b22 !important; color: #e6edf3; }
      .muted { color: #8b949e !important; }
    }

    header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 12px 16px;
      border-bottom: 1px solid #d0d7de;
    }

    header h2 { font-size: 16px; margin: 0; }

    .close {
      background: none;
      border: none;
      font-size: 20px;
      cursor: pointer;
      color: inherit;
    }

    .body {
      padding: 16px;
      overflow-y: auto;
      flex: 1;
    }

    .card {
      border: 1px solid #d0d7de;
      border-radius: 6px;
      padding: 12px;
      margin-bottom: 12px;
    }

    .card h3 {
      font-size: 13px;
      text-transform: uppercase;
      letter-spacing: .04em;
      margin: 0 0 8px;
    }

    .muted { color: #59636e; }
    .score { font-size: 32px; font-weight: 700; }

    .check {
      display: flex;
      justify-content: space-between;
      padding: 2px 0;
    }

    .pass { color: #1a7f37; }
    .fail { color: #cf222e; }

    .shield {
      background: #fff8c5;
      color: #4d2d00;
      border: 1px solid #d4a72c;
      border-radius: 6px;
      padding: 10px;
      margin-bottom: 12px;
    }

    .error {
      background: #ffebe9;
      color: #82071e;
      border: 1px solid #ff8182;
      border-radius: 6px;
      padding: 10px;
      margin-bottom: 12px;
    }

    .ok {
      background: #dafbe1;
      color: #116329;
      border: 1px solid #4ac26b;
      border-radius: 6px;
      padding: 10px;
      margin-top: 8px;
    }

    pre {
      background: #f6f8fa;
      border-radius: 6px;
      padding: 8px;
      overflow-x: auto;
      white-space: pre-wrap;
      overflow-wrap: anywhere;
      font: 12px/1.45 ui-monospace, SFMono-Regular, Menlo, monospace;
      margin: 8px 0;
      max-height: 280px;
    }

    button.action {
      padding: 5px 12px;
      border-radius: 6px;
      border: 1px solid rgba(31,35,40,.15);
      cursor: pointer;
      font: inherit;
      font-weight: 600;
      margin-right: 6px;
      margin-top: 8px;
    }

    button.approve {
      background: #1f883d;
      color: #fff;
    }

    button.reject {
      background: #f6f8fa;
      color: #cf222e;
    }

    button.undo {
      background: #f6f8fa;
      color: #1f2328;
    }

    button:disabled {
      opacity: .5;
      cursor: not-allowed;
    }

    .tag {
      display: inline-block;
      font-size: 12px;
      padding: 0 8px;
      border-radius: 10px;
      border: 1px solid #d0d7de;
      margin: 0 4px 4px 0;
    }

    .proposal-type {
      display: inline-block;
      font-size: 11px;
      font-weight: 600;
      border: 1px solid #d0d7de;
      border-radius: 12px;
      padding: 2px 8px;
      margin-bottom: 8px;
    }

    .editor {
      width: 100%;
      box-sizing: border-box;
      padding: 10px;
      margin: 8px 0 12px;
      border: 1px solid #8c959f;
      border-radius: 6px;
      background: #fff;
      color: #1f2328;
      font: 13px/1.5 ui-monospace, SFMono-Regular, Menlo, monospace;
      resize: vertical;
    }

    .metadata-editor {
      font-family: inherit;
      min-height: 70px;
    }

    .current-file {
      background: #f6f8fa;
      margin-top: 4px;
    }

    details.current {
      margin: 8px 0;
    }

    details.current summary {
      cursor: pointer;
      font-weight: 600;
    }

    .license-editor {
      min-height: 260px;
      max-height: 420px;
      white-space: pre;
      overflow: auto;
    }

    .field-label {
      display: block;
      font-weight: 600;
      margin-top: 10px;
      margin-bottom: 4px;
    }

    .field {
      width: 100%;
      box-sizing: border-box;
      padding: 8px;
      border: 1px solid #8c959f;
      border-radius: 6px;
      background: #fff;
      color: #1f2328;
      font: inherit;
    }

    .license-meta {
      border: 1px solid #d0d7de;
      border-radius: 6px;
      padding: 8px;
      margin: 8px 0;
      overflow-wrap: anywhere;
    }

    @media (prefers-color-scheme: dark) {
      .editor, .field {
        background: #161b22;
        color: #e6edf3;
        border-color: #484f58;
      }
      button.reject, button.undo {
        background: #21262d;
        color: #e6edf3;
      }
      .license-meta { border-color: #30363d; }
      .current-file { background: #0d1117; }
    }

    a { color: #0969da; }

    .spinner {
      padding: 24px 0;
      text-align: center;
    }
  `;

  let shadow = null;
  let bodyEl = null;

  // -----------------------------------------------------------
  // Panel lifecycle
  // -----------------------------------------------------------

  function openPanel() {
    const repo = currentRepo();
    if (!repo) return;

    let host = document.getElementById(HOST_ID);

    if (!host) {
      host = el("div", { attrs: { id: HOST_ID } });
      document.body.appendChild(host);

      shadow = host.attachShadow({ mode: "open" });
      shadow.appendChild(el("style", { text: PANEL_CSS }));
    } else {
      shadow = host.shadowRoot;
      [...shadow.querySelectorAll(".panel")].forEach((panel) => panel.remove());
    }

    bodyEl = el("div", { cls: "body" });

    const panel = el("div", { cls: "panel" }, [
      el("header", {}, [
        el("h2", { text: `R.E.P.O. · ${repo}` }),
        el("button", {
          cls: "close",
          text: "×",
          attrs: { title: "Close", type: "button" },
          on: { click: closePanel }
        })
      ]),
      bodyEl
    ]);

    shadow.appendChild(panel);
    runAnalysis(repo);
  }

  function closePanel() {
    const host = document.getElementById(HOST_ID);
    if (host) host.remove();

    shadow = null;
    bodyEl = null;
  }

  function showError(message, container = bodyEl) {
    if (!container) return;
    container.appendChild(el("div", { cls: "error", text: message }));
  }

  // -----------------------------------------------------------
  // Analysis
  // -----------------------------------------------------------

  async function runAnalysis(repo) {
    if (!bodyEl) return;

    bodyEl.replaceChildren(
      el("div", {
        cls: "spinner muted",
        text: "Reading the repository…"
      })
    );

    const response = await api("/analyze", { repo });

    if (!bodyEl) return;

    bodyEl.replaceChildren();

    if (!response.ok) {
      showError(apiError(response));

      bodyEl.appendChild(
        el("button", {
          cls: "action undo",
          text: "Retry",
          on: { click: () => runAnalysis(repo) }
        })
      );

      return;
    }

    renderResult(response.data);
  }

  // -----------------------------------------------------------
  // Analysis rendering
  // -----------------------------------------------------------

  function renderResult(data) {
    if (!bodyEl) return;

    if (data.shield && data.shield.flagged) {
      const box = el("div", { cls: "shield" }, [
        el("strong", {
          text: "Shield: suspicious repository instructions detected."
        }),
        el("div", {
          text: "The agent treats repository content as data. " +
            "Review the analysis carefully. Writes are blocked."
        })
      ]);

      const list = el("ul");

      for (const warning of data.shield.warnings || []) {
        list.appendChild(el("li", { text: warning }));
      }

      box.appendChild(list);
      bodyEl.appendChild(box);
    }

    bodyEl.appendChild(
      el("div", { cls: "card" }, [
        el("h3", { text: "Summary" }),
        el("div", {
          text: data.summary || "No summary available."
        })
      ])
    );

    const license = data.license || {};

    bodyEl.appendChild(
      el("div", { cls: "card" }, [
        el("h3", { text: "License" }),
        el("div", {}, [
          el("strong", {
            text: license.name || "None found"
          })
        ]),
        el("div", {
          cls: "muted",
          text: license.explanation || ""
        })
      ])
    );

    if (data.languages && Object.keys(data.languages).length) {
      const total =
        Object.values(data.languages).reduce(
          (sum, bytes) => sum + bytes,
          0
        ) || 1;

      const tags = el("div");

      for (
        const [language, bytes] of
        Object.entries(data.languages).sort((a, b) => b[1] - a[1])
      ) {
        tags.appendChild(
          el("span", {
            cls: "tag",
            text: `${language} ${Math.round((bytes / total) * 100)}%`
          })
        );
      }

      bodyEl.appendChild(
        el("div", { cls: "card" }, [
          el("h3", { text: "Languages" }),
          tags
        ])
      );
    }

    if (data.score) {
      const card = el("div", { cls: "card" }, [
        el("h3", { text: "Health score" }),
        el("div", {
          cls: "score",
          text: `${data.score.total}/100`
        })
      ]);

      for (const check of data.score.checks || []) {
        card.appendChild(
          el("div", { cls: "check" }, [
            el("span", {
              cls: check.passed ? "pass" : "fail",
              text: `${check.passed ? "✓" : "✗"} ${check.name}`
            }),
            el("span", {
              cls: "muted",
              text: `${check.points}/${check.max}`
            })
          ])
        );
      }

      if (data.score.explanation) {
        card.appendChild(
          el("p", {
            cls: "muted",
            text: data.score.explanation
          })
        );
      }

      bodyEl.appendChild(card);
    }

    const proposals = data.proposals || [];

    bodyEl.appendChild(
      el("div", {}, [
        el("h3", { text: "Proposed improvements" }),
        el("p", {
          cls: "muted",
          text: "Each proposal is independent. Approving one does not " +
            "approve the others. Rejecting only dismisses it here."
        })
      ])
    );

    if (!proposals.length) {
      bodyEl.appendChild(
        el("div", { cls: "card" }, [
          el("div", {
            cls: "muted",
            text: "Nothing to fix. Nice repository!"
          })
        ])
      );
      return;
    }

    for (const proposal of proposals) {
      bodyEl.appendChild(
        renderProposal(
          data.run_id,
          proposal,
          data.can_write,
          data.writes_blocked,
          Boolean(data.external)
        )
      );
    }
  }

  // -----------------------------------------------------------
  // License preview
  // -----------------------------------------------------------

  async function previewLicense(
    runId,
    proposal,
    licenseKey,
    copyrightHolder,
    year,
    previewButton,
    approveButton,
    previewContainer,
    card
  ) {
    previewButton.disabled = true;
    previewButton.textContent = "Loading official license…";
    approveButton.disabled = true;
    previewContainer.replaceChildren();

    const response = await api("/license-preview", {
      run_id: runId,
      proposal_id: proposal.id,
      license_key: licenseKey,
      copyright_holder: copyrightHolder,
      year: Number(year)
    });

    previewButton.disabled = false;
    previewButton.textContent = "Preview license";

    if (!response.ok) {
      showError(
        `License preview failed: ${apiError(response)}`,
        card
      );
      return null;
    }

    const result = response.data || {};

    const fileContent =
      typeof result.file_content === "string"
        ? result.file_content
        : typeof result.content === "string"
          ? result.content
          : null;

    if (!fileContent || !fileContent.trim()) {
      showError("The backend returned an empty license preview.", card);
      return null;
    }

    if (fileContent.length > MAX_FILE_CHARS) {
      showError(
        `The license exceeds the ${MAX_FILE_CHARS.toLocaleString()}-character limit.`,
        card
      );
      return null;
    }

    // IMPORTANT:
    // server.py returns content_hash for the generated license preview.
    // It does NOT return diff_hash here.
    if (
      typeof result.content_hash !== "string" ||
      !result.content_hash.trim()
    ) {
      showError(
        "The backend did not return the license content hash. Approval is unavailable.",
        card
      );
      return null;
    }

    const preview = {
      licenseKey,
      fileContent,
      contentHash: result.content_hash,
      htmlUrl: result.html_url || result.url || null,
      name: result.name || licenseKey
    };

    previewContainer.appendChild(
      el("div", {
        cls: "license-meta",
        text: `${preview.name} · ${fileContent.length.toLocaleString()} characters`
      })
    );

    previewContainer.appendChild(
      el("p", {
        cls: "muted",
        text: "Review the complete official license text below. " +
          "The text is read-only so the approved content remains identical " +
          "to the previewed official template."
      })
    );

    const textArea = el("textarea", {
      cls: "editor license-editor",
      attrs: {
        rows: "18",
        readonly: "",
        spellcheck: "false",
        "aria-label": "Complete official license text"
      }
    });

    textArea.value = fileContent;
    previewContainer.appendChild(textArea);

    if (
      preview.htmlUrl &&
      /^https:\/\/github\.com\//.test(preview.htmlUrl)
    ) {
      const link = el("a", {
        text: "View official license source on GitHub"
      });

      link.href = preview.htmlUrl;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      previewContainer.appendChild(link);
    }

    previewContainer.appendChild(
      el("div", {
        cls: "ok",
        text: "Preview ready. You can now approve this license."
      })
    );

    approveButton.disabled = false;
    return preview;
  }

  // -----------------------------------------------------------
  // Proposal rendering
  // -----------------------------------------------------------
  //
  // renderProposal() draws what every proposal has in common: the
  // header, the notes, the Reject and Approve buttons, and what happens
  // after Approve is pressed. What belongs to one kind of proposal (the
  // license picker, the file editor, the description editor, the topics
  // editor) is built by one function per kind. Each returns the same
  // "section" object:
  //
  //   controls        form controls to lock while the approval runs
  //   editors         editors to remove once the approval succeeded
  //   startsDisabled  Approve stays disabled until the section enables it
  //   startTitle      the tooltip that explains why
  //   attach(button)  called once the Approve button exists
  //   blocksApproval()  true while Approve must stay disabled
  //   collect()       returns { error } or { fields, confirmation }:
  //                   the request fields to add and the question to ask

  function buildNoSection() {
    return {
      controls: [],
      editors: [],
      startsDisabled: false,
      startTitle: "",
      attach() {},
      blocksApproval: () => false,
      collect: () => ({ fields: {}, confirmation: "" })
    };
  }

  function buildLicenseSection(ctx) {
    const { card, runId, proposal, canWrite, writesBlocked } = ctx;

    card.appendChild(
      el("p", {
        cls: "muted",
        text: "No license was detected. Choose a license, review " +
          "its complete official text, and approve it. The license " +
          "will be added as LICENSE through a pull request."
      })
    );

    const options = proposal.license_options || {};

    const licenseSelect = el("select", {
      cls: "field",
      attrs: { "aria-label": "Choose a license" }
    });

    for (const [key, option] of Object.entries(options)) {
      const normalizedKey = getLicenseOptionKey(option, key);

      licenseSelect.appendChild(
        el("option", {
          text: getLicenseOptionName(option, key),
          attrs: { value: normalizedKey }
        })
      );
    }

    card.appendChild(
      el("label", {
        cls: "field-label",
        text: "License"
      })
    );
    card.appendChild(licenseSelect);

    const copyrightInput = el("input", {
      cls: "field",
      attrs: {
        type: "text",
        maxlength: "120",
        placeholder: "Your name or organization",
        "aria-label": "Copyright holder"
      }
    });

    card.appendChild(
      el("label", {
        cls: "field-label",
        text: "Copyright holder"
      })
    );
    card.appendChild(copyrightInput);

    const yearInput = el("input", {
      cls: "field",
      attrs: {
        type: "number",
        min: "1970",
        max: "2100",
        "aria-label": "Copyright year"
      }
    });

    yearInput.value = String(new Date().getFullYear());

    card.appendChild(
      el("label", {
        cls: "field-label",
        text: "Copyright year"
      })
    );
    card.appendChild(yearInput);

    card.appendChild(
      el("p", {
        cls: "muted",
        text: "Choose the license carefully. This is a legal document. " +
          "R.E.P.O. does not choose legal terms on your behalf."
      })
    );

    const previewContainer = el("div");

    const previewButton = el("button", {
      cls: "action undo",
      text: "Preview license",
      attrs: { type: "button" }
    });

    card.appendChild(previewButton);
    card.appendChild(previewContainer);

    // The preview the reviewer last looked at. Approval sends exactly this.
    let approvedLicensePreview = null;

    return {
      controls: [licenseSelect, copyrightInput, yearInput, previewButton],
      editors: [],
      startsDisabled: true,
      startTitle: "Preview the complete official license before approving.",
      blocksApproval: () => !approvedLicensePreview,

      attach(approveButton) {
        previewButton.addEventListener("click", async () => {
          if (writesBlocked || !canWrite) return;

          const licenseKey = licenseSelect.value;
          const copyrightHolder = copyrightInput.value.trim();
          const year = yearInput.value.trim();

          if (!licenseKey) {
            showError("Choose a license first.", card);
            return;
          }

          if (!copyrightHolder) {
            showError(
              "Enter the copyright holder before previewing.",
              card
            );
            return;
          }

          if (
            copyrightHolder.length > 120 ||
            /[\r\n]/.test(copyrightHolder)
          ) {
            showError(
              "The copyright holder must be 1–120 characters on one line.",
              card
            );
            return;
          }

          const numericYear = Number(year);

          if (
            !Number.isInteger(numericYear) ||
            numericYear < 1970 ||
            numericYear > 2100
          ) {
            showError(
              "Enter a valid copyright year between 1970 and 2100.",
              card
            );
            return;
          }

          approvedLicensePreview = null;
          approveButton.disabled = true;

          approvedLicensePreview = await previewLicense(
            runId,
            proposal,
            licenseKey,
            copyrightHolder,
            numericYear,
            previewButton,
            approveButton,
            previewContainer,
            card
          );
        });

        // Any change to license selection or copyright information
        // invalidates the previous preview.
        const invalidatePreview = () => {
          approvedLicensePreview = null;
          approveButton.disabled = true;
          previewContainer.replaceChildren();
        };

        licenseSelect.addEventListener("change", invalidatePreview);
        copyrightInput.addEventListener("input", invalidatePreview);
        yearInput.addEventListener("input", invalidatePreview);
      },

      collect() {
        // License approval uses the exact latest preview.
        if (!approvedLicensePreview) {
          return { error: "Preview the complete license before approving it." };
        }

        // Do not send the preview's hash as diff_hash. The backend
        // independently verifies the submitted file_content against the
        // content_hash stored during /license-preview.
        return {
          fields: {
            license_key: approvedLicensePreview.licenseKey,
            file_content: approvedLicensePreview.fileContent
          },
          confirmation:
            `Approve ${approvedLicensePreview.name} and create a pull request adding LICENSE?`
        };
      }
    };
  }

  function buildFileSection(ctx) {
    const { card, proposal } = ctx;

    let contentEditor = null;

    if (typeof proposal.file_content === "string") {
      const filePath = proposal.file_path || "the proposed file";

      // The file as it is now, read only, so the reviewer can see what the
      // proposal keeps and what it adds.
      if (
        typeof proposal.current_content === "string" &&
        proposal.current_content.length > 0
      ) {
        const currentView = el("textarea", {
          cls: "editor current-file",
          attrs: {
            rows: "10",
            readonly: "",
            spellcheck: "false",
            "aria-label": `Current ${filePath} content, read only`
          }
        });

        currentView.value = proposal.current_content;

        card.appendChild(
          el("details", { cls: "current", attrs: { open: "" } }, [
            el("summary", { text: `Current ${filePath} (read only)` }),
            currentView
          ])
        );
      } else if (proposal.current_content === "") {
        card.appendChild(
          el("p", {
            cls: "muted",
            text: `The current ${filePath} is empty.`
          })
        );
      } else if (proposal.current_content === null) {
        card.appendChild(
          el("p", {
            cls: "muted",
            text: `${filePath} does not exist yet. Approving creates it.`
          })
        );
      }

      card.appendChild(
        el("p", {
          cls: "muted",
          text: `Review and edit ${filePath} before approving.`
        })
      );

      contentEditor = el("textarea", {
        cls: "editor",
        attrs: {
          rows: "18",
          spellcheck: "false",
          "aria-label": `Edit proposed ${proposal.file_path || "file"} content`
        }
      });

      contentEditor.value = proposal.file_content;
      card.appendChild(contentEditor);
    }

    return {
      controls: contentEditor ? [contentEditor] : [],
      editors: contentEditor ? [contentEditor] : [],
      startsDisabled: false,
      startTitle: "",
      attach() {},
      blocksApproval: () => false,

      collect() {
        const approvedContent = contentEditor
          ? contentEditor.value
          : proposal.file_content;

        if (
          typeof approvedContent !== "string" ||
          !approvedContent.trim()
        ) {
          return { error: "The file content cannot be empty." };
        }

        if (approvedContent.length > MAX_FILE_CHARS) {
          return {
            error:
              `The file content exceeds the ${MAX_FILE_CHARS.toLocaleString()}-character limit.`
          };
        }

        return {
          fields: { file_content: approvedContent },
          confirmation:
            `Approve this change and create a pull request for ${proposal.file_path}?`
        };
      }
    };
  }

  function buildDescriptionSection(ctx) {
    const { card, proposal, isExternal } = ctx;

    card.appendChild(
      el("p", {
        cls: "muted",
        text: isExternal
          ? "This updates the description of your fork, not the original repository."
          : "Review or edit the repository description before approving."
      })
    );

    const descriptionEditor = el("textarea", {
      cls: "editor metadata-editor",
      attrs: {
        rows: "3",
        maxlength: "350",
        spellcheck: "true",
        "aria-label": "Repository description"
      }
    });

    descriptionEditor.value =
      proposal.suggested_description || proposal.body || "";

    card.appendChild(descriptionEditor);
    card.appendChild(
      el("div", {
        cls: "muted",
        text: "Maximum 350 characters."
      })
    );

    return {
      controls: [descriptionEditor],
      editors: [descriptionEditor],
      startsDisabled: false,
      startTitle: "",
      attach() {},
      blocksApproval: () => false,

      collect() {
        const description = descriptionEditor.value.trim();

        if (!description) {
          return { error: "The repository description cannot be empty." };
        }

        if (description.length > 350) {
          return { error: "The description cannot exceed 350 characters." };
        }

        return {
          fields: { description },
          confirmation: isExternal
            ? "Approve this change and update the description of your fork?"
            : "Approve this change and update the repository description?"
        };
      }
    };
  }

  function buildTopicsSection(ctx) {
    const { card, proposal, isExternal } = ctx;

    card.appendChild(
      el("p", {
        cls: "muted",
        text: isExternal
          ? "These topics will be applied to your fork only, not the original repository."
          : "Edit the suggested topics. Separate topics with commas."
      })
    );

    const topicsEditor = el("textarea", {
      cls: "editor metadata-editor",
      attrs: {
        rows: "3",
        spellcheck: "false",
        "aria-label": "Repository topics"
      }
    });

    topicsEditor.value = (
      proposal.suggested_topics || []
    ).join(", ");

    card.appendChild(topicsEditor);
    card.appendChild(
      el("div", {
        cls: "muted",
        text: "Maximum 20 topics. Use letters, numbers, and hyphens."
      })
    );

    return {
      controls: [topicsEditor],
      editors: [topicsEditor],
      startsDisabled: false,
      startTitle: "",
      attach() {},
      blocksApproval: () => false,

      collect() {
        const topics = topicsEditor.value
          .split(",")
          .map((topic) => topic.trim().toLowerCase())
          .filter(Boolean);

        const uniqueTopics = [...new Set(topics)];

        if (uniqueTopics.length > 20) {
          return { error: "A maximum of 20 topics is allowed." };
        }

        const invalidTopic = uniqueTopics.find(
          (topic) => !/^[a-z0-9][a-z0-9-]{0,49}$/.test(topic)
        );

        if (invalidTopic) {
          return {
            error:
              `Invalid topic: ${invalidTopic}. Use lowercase letters, numbers, and hyphens.`
          };
        }

        return {
          fields: { topics: uniqueTopics },
          confirmation: isExternal
            ? "Approve this change and update topics on your fork?"
            : "Approve this change and update the repository topics?"
        };
      }
    };
  }

  // A Map, not an object: a kind sent by the backend must never be able
  // to reach an inherited property such as "constructor".
  const SECTION_BUILDERS = new Map([
    ["add_license", buildLicenseSection],
    ["open_pr", buildFileSection],
    ["update_description", buildDescriptionSection],
    ["update_topics", buildTopicsSection]
  ]);

  function buildSection(kind, ctx) {
    const build = SECTION_BUILDERS.get(kind);
    return build ? build(ctx) : buildNoSection();
  }

  function renderProposal(
    runId,
    proposal,
    canWrite,
    writesBlocked,
    isExternal
  ) {
    const kind = proposal.kind;

    const executable = isExecutable(kind);
    const card = el("div", { cls: "card" });

    card.appendChild(
      el("span", {
        cls: "proposal-type",
        text: getActionLabel(kind)
      })
    );

    card.appendChild(
      el("h3", {
        text: proposal.title || "Untitled proposal"
      })
    );

    if (proposal.description) {
      card.appendChild(
        el("p", {
          cls: "muted",
          text: proposal.description
        })
      );
    }

    const section = buildSection(kind, {
      card,
      runId,
      proposal,
      canWrite,
      writesBlocked,
      isExternal
    });

    if (!executable) {
      card.appendChild(
        el("p", {
          cls: "muted",
          text: "This recommendation does not have an executable approval action yet. Rejecting it only dismisses it."
        })
      );
    }

    if (writesBlocked) {
      card.appendChild(
        el("p", {
          cls: "muted",
          text: "Writing actions are blocked by the security checks."
        })
      );
    } else if (!canWrite && executable) {
      card.appendChild(
        el("p", {
          cls: "muted",
          text: "Writing is not enabled for this repository."
        })
      );
    }

    const actions = el("div");

    const rejectButton = el("button", {
      cls: "action reject",
      text: "Reject",
      attrs: { type: "button" }
    });

    rejectButton.addEventListener("click", () => card.remove());
    actions.appendChild(rejectButton);

    const approveButton = el("button", {
      cls: "action approve",
      text: "Approve",
      attrs: { type: "button" }
    });

    const canApprove =
      executable &&
      Boolean(canWrite) &&
      !writesBlocked;

    approveButton.disabled = !canApprove || section.startsDisabled;

    if (!executable) {
      approveButton.title =
        "This recommendation does not have an executable action yet.";
    } else if (writesBlocked) {
      approveButton.title = "Writing actions are blocked.";
    } else if (!canWrite) {
      approveButton.title = "Writing is not enabled.";
    } else if (section.startTitle) {
      approveButton.title = section.startTitle;
    }

    section.attach(approveButton);

    const lockControls = (locked) => {
      for (const control of section.controls) control.disabled = locked;
    };

    approveButton.addEventListener("click", async () => {
      if (!canApprove || approveButton.disabled) return;

      const requestBody = {
        run_id: runId,
        proposal_id: proposal.id,

        // Keep the original proposal hash.
        // /license-preview returns content_hash, not diff_hash.
        diff_hash: proposal.diff_hash
      };

      const collected = section.collect();

      if (collected.error) {
        showError(collected.error, card);
        return;
      }

      Object.assign(requestBody, collected.fields);

      if (!confirm(collected.confirmation)) return;

      approveButton.disabled = true;
      rejectButton.disabled = true;
      approveButton.textContent = "Processing...";
      lockControls(true);

      try {
        const response = await api("/approve", requestBody);

        if (!response.ok) {
          throw new Error(apiError(response));
        }

        const result = response.data;

        if (!result || !result.action_id) {
          throw new Error(
            "The backend did not return a valid action ID."
          );
        }

        for (const editor of section.editors) editor.remove();

        approveButton.textContent = "Approved";
        renderDone(result, card, actions, kind);

      } catch (error) {
        approveButton.disabled = false;
        rejectButton.disabled = false;
        lockControls(false);

        approveButton.textContent = "Approve";

        if (section.blocksApproval()) {
          approveButton.disabled = true;
        }

        showError(
          `Approval failed: ${error.message || String(error)}`,
          card
        );
      }
    });

    actions.appendChild(approveButton);
    card.appendChild(actions);

    return card;
  }

  // -----------------------------------------------------------
  // Successful GitHub operation and Undo
  // -----------------------------------------------------------

  function renderDone(result, status, actions, proposalKind) {
    const successBox = el("div", { cls: "ok" });

    let message = "Action completed successfully.";

    if (proposalKind === "open_pr") {
      message = "Pull request created successfully.";
    } else if (proposalKind === "add_license") {
      message = "License pull request created successfully.";
    } else if (proposalKind === "update_description") {
      message = "Repository description updated successfully.";
    } else if (proposalKind === "update_topics") {
      message = "Repository topics updated successfully.";
    } else if (proposalKind === "create_issue") {
      message = "Issue created successfully.";
    }

    if (result.already_done) {
      message = "This action was already completed.";
    }

    successBox.appendChild(el("div", { text: message }));

    if (
      result.external &&
      proposalKind !== "open_pr" &&
      proposalKind !== "add_license"
    ) {
      successBox.appendChild(
        el("div", {
          text: "The change was applied to your fork only."
        })
      );
    }

    if (
      result.url &&
      /^https:\/\/github\.com\//.test(result.url)
    ) {
      const link = el("a", {
        text: result.number
          ? `Open GitHub #${result.number}`
          : "Open on GitHub"
      });

      link.href = result.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      successBox.appendChild(link);
    }

    if (result.fork) {
      successBox.appendChild(
        el("div", { text: `Fork: ${result.fork}` })
      );
    }

    status.appendChild(successBox);

    const undoButton = el("button", {
      cls: "action undo",
      text: "Undo",
      attrs: { type: "button" }
    });

    undoButton.addEventListener("click", async () => {
      undoButton.disabled = true;
      undoButton.textContent = "Undoing…";

      const response = await api("/undo", {
        action_id: result.action_id
      });

      if (!response.ok) {
        undoButton.disabled = false;
        undoButton.textContent = "Undo";
        showError(apiError(response), status);
        return;
      }

      undoButton.textContent = "Undone";

      status.appendChild(
        el("div", {
          cls: "muted",
          text: response.data?.note ||
            "The action was successfully undone."
        })
      );
    });

    actions.appendChild(undoButton);
  }

  // -----------------------------------------------------------
  // GitHub SPA navigation
  // -----------------------------------------------------------

  let lastUrl = location.href;

  function onNavigate() {
    if (location.href !== lastUrl) {
      const previousParts = new URL(lastUrl).pathname
        .split("/")
        .filter(Boolean);

      const previousRepo = previousParts.length >= 2
        ? previousParts.slice(0, 2).join("/")
        : null;

      lastUrl = location.href;

      if (currentRepo() !== previousRepo) {
        closePanel();
      }
    }

    injectButton();
  }

  document.addEventListener("turbo:load", onNavigate);
  document.addEventListener("turbo:render", onNavigate);
  window.addEventListener("popstate", onNavigate);

  let pending = false;

  new MutationObserver(() => {
    if (pending) return;

    pending = true;

    requestAnimationFrame(() => {
      pending = false;
      onNavigate();
    });
  }).observe(document.documentElement, {
    childList: true,
    subtree: true
  });

  injectButton();
})();
