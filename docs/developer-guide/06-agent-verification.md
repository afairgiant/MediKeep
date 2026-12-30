# Agent verification and pstack

**Last Updated:** December 27, 2026

MediKeep accepts contributions from people and from coding agents. This page is the project setup for proving a change against the real app with any coding agent, and for using [pstack](https://github.com/cursor/plugins/tree/main/pstack) where it is available.

---

## What lives in this repo

| Path | Purpose |
| --- | --- |
| `AGENTS.md` | Always-on agent rules: fake data only, when to verify, port ownership |
| `.agents/skills/verify-medikeep/` | Drive the MediKeep UI the way a user does and capture proof |
| `.agents/skills/verify-patient-access/` | Check patient ownership, sharing, privacy, and expiry against the access service |

The skills follow the [Agent Skills](https://agentskills.io/specification) format: a folder with a `SKILL.md` plus scripts. The scripts are plain Bash and Python, so they run the same under any agent or by hand.

---

## Set up your agent

| Agent | Reads `AGENTS.md` | Finds `.agents/skills/` | Extra setup |
| --- | --- | --- | --- |
| Cursor | Yes | Yes | None |
| OpenAI Codex | Yes | Yes | None |
| GitHub Copilot | Yes | Yes | None |
| Gemini CLI | No (reads `GEMINI.md`) | Yes | Add `AGENTS.md` to `context.fileName` |
| Claude Code | No (reads `CLAUDE.md`) | No (reads `.claude/skills/`) | Import `AGENTS.md` and link the skills |

**Gemini CLI.** In `~/.gemini/settings.json`:

```json
{ "context": { "fileName": ["AGENTS.md", "GEMINI.md"] } }
```

**Claude Code.** `CLAUDE.md` and `.claude/` are gitignored in this repo, so this setup stays local. From the repo root:

```bash
printf '@AGENTS.md\n' >> CLAUDE.md
mkdir -p .claude/skills
ln -s ../../.agents/skills/verify-medikeep .claude/skills/verify-medikeep
ln -s ../../.agents/skills/verify-patient-access .claude/skills/verify-patient-access
```

**Browser.** UI verification needs a browser the agent can drive: Cursor's built-in browser, or a browser MCP server such as [Playwright MCP](https://github.com/microsoft/playwright-mcp) or [Chrome DevTools MCP](https://github.com/ChromeDevTools/chrome-devtools-mcp) for other agents. Without one, the agent should report that it cannot verify the UI rather than substitute API calls.

---

## Prove a UI change

From the repo root, with Docker, the Python venv, and `frontend/node_modules` in place:

```bash
.agents/skills/verify-medikeep/scripts/control-medikeep launch
.agents/skills/verify-medikeep/scripts/control-medikeep doctor
```

Then follow `.agents/skills/verify-medikeep/features/README.md`. Tear down with:

```bash
.agents/skills/verify-medikeep/scripts/control-medikeep stop
```

The launch uses ports **3000** and **8000**, a throwaway Postgres on **127.0.0.1:5433**, and a fresh `admin` / `admin123` account. The first login forces a password change. Proof files stay in `/tmp/medikeep-verify-evidence/<run_id>/` after cleanup.

Do not point verification at a personal development database.

---

## Prove a patient-access change

```bash
.venv/bin/python .agents/skills/verify-patient-access/scripts/check_patient_access.py
```

A pass means `PatientAccessService.can_access_patient` and `accessible_patient_ids` match the access oracle for the enumerated matrix. See the skill for bounds and the broken-variant command that shows the check can fail.

---

## Optional: pstack

pstack ships for Cursor and Claude Code. Other agents can still use everything above; they just don't get the pstack workflow skills.

**Cursor**

1. Install the plugin: `/add-plugin pstack`
2. Run `/setup-pstack` and choose models for your machine
3. Start rigorous work with `/poteto-mode`

**Claude Code**

1. `/plugin marketplace add cursor/plugins`, then `/plugin install pstack@cursor-plugins`
2. Run `/pstack:setup-pstack`
3. Start rigorous work with `/pstack:poteto-mode`

When routes or labels change, keep the feature map honest with pstack's `maintain-verification-skill`, pointed at `.agents/skills/verify-medikeep/`.

pstack model choices are per user (`~/.cursor/rules/pstack-models.mdc` or `~/.claude/rules/pstack-models.md`). They are not committed to MediKeep.

---

## Medical data safety

The same rules as the [Contributing Guide](05-contributing.md#medical-data-safety) apply to agent runs: fake data only, no PHI in logs, screenshots, or commits.
