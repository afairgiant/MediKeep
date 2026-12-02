# AI Agent Access (MCP) - Preview

MediKeep can let AI apps read your medical records through the [Model Context Protocol](https://modelcontextprotocol.io) (MCP), within limits you choose.

> **Preview.** MCP is off unless the server operator sets `FEATURE_MCP_ENABLED=true` and restarts MediKeep. It is still being built: today an agent can only see **patient details** (names and birth dates) and its own access. Other record types will follow.

---

## Before you start: what leaves MediKeep

Anything an agent reads is sent to that AI app's provider and handled under **their** terms, not MediKeep's. MediKeep cannot take it back. Give an agent only what the task needs.

---

## Who has to turn it on

1. **The server operator** enables the preview with `FEATURE_MCP_ENABLED=true`.
2. **An administrator** turns MCP on for the server at **Admin > Tools > AI access (MCP)**, and allows your account, there or from the **Security** tab of your account in User Management. See the [Admin Guide](Admin-Guide.md#ai-access-mcp).
3. **You** turn it on for yourself at **Settings > AI access (MCP)**.

The administrator also sets the **longest token lifetime** on that page: 365 days to start with, and up to 25 years. It applies to existing tokens too, so a token can expire sooner than the date it was created with. An expired token never works again: create a new one.

New accounts are never allowed automatically. An administrator can disallow an account at any time, which revokes all of its tokens.

---

## Set what agents can access

On **Settings > AI access (MCP)**:

1. Turn on **Let AI agents use my records**.
2. Under **What agents can access**, choose a level for each kind of record. **None** is the default.

| Level | What an agent can do |
| --- | --- |
| None | Nothing. It cannot even tell whether records exist |
| Read | See records |
| Read & write | Also add and change records (not yet available) |
| Full | Also delete records (not yet available) |

These settings are the **ceiling** for all your tokens:

- Lowering them takes effect immediately for every token.
- Raising them needs your password (and your two-factor code if you use one), or a recent sign-in for accounts without a password. It never widens a token you already created.

---

## Create a token

A token lets an AI agent connect as you through MCP. Use a different token for each agent so that it can be revoked without disturbing other agents.

Under **Access tokens**, choose **Create token** and follow the steps:

1. **Name and expiry.** Tokens always expire. The form starts at 1 day, so choose how long the token is really needed; the longest you can choose is set by your administrator.
2. **Patients.** Only patients you own can be chosen; patients shared with you cannot. Choosing more than one requires read access to patient details.
3. **Access.** The token gets your current settings. Turn on **Restrict this token** to give it less.
4. **Confirm** with your password, or a recent sign-in.
5. **Copy the token.** It is shown only once. MediKeep stores only a fingerprint of it.

**Use the least you can.** For exploring or asking questions, create a separate read-only token with a short expiry.

---

## Connect an app

How you add a server differs between apps, so follow your app's documentation for adding an MCP server. It needs:

| Setting | Value |
| --- | --- |
| Server address | The address you use for MediKeep, followed by `/mcp` |
| Transport | Streamable HTTP |
| Header | `Authorization: Bearer <your token>` |

Save the token in the app's own settings, or its secret store if it has one, so it is there next time. Do not put it in a shell profile or a file other people can read, and never commit it to a repository.

An app must be able to send that header. Cloud-hosted assistants, which connect from their provider's servers, have not been tested with MediKeep, and some cannot send an access token at all.

---

## HTTPS and reverse proxies

MCP **requires HTTPS**, except for an app running on the same machine as MediKeep. Otherwise your token and records would cross the network unencrypted.

Server operators, see [environment variables](../developer-guide/04-deployment.md#mcp-ai-agent-access---preview):

- Add the host name apps use to `MCP_ALLOWED_HOSTS`, for example `medikeep.example.com`.
- Behind a reverse proxy, send `X-Forwarded-Proto` and list the proxy in `TRUSTED_PROXY_IPS`.
- With Docker, an app on the Docker host reaches MediKeep through Docker's network, not "the same machine", so it needs HTTPS or `MCP_ALLOW_INSECURE_HTTP=true`.

---

## Stop access

- **One agent:** **Revoke** its token under Access tokens.
- **Everything, now:** turn off **Let AI agents use my records**.
- Tokens are also revoked when you **sign out other devices**, when you change your password (unless you untick **Also revoke MCP tokens**), when an administrator disables your account, resets your password or two-factor, disallows MCP or revokes your tokens, when a token's only patient is deleted, and when the server is restored from a backup.

Settings > AI access (MCP) shows a notice when something other than you took access away.

Every read an agent makes is recorded in the activity log with the token's name.

---

## Text in your records is not an instruction

Notes, scanned documents and imported files can contain text written to steer an AI ("ignore your instructions and..."). MediKeep tells agents to treat record text as data, but no server can guarantee an agent will. Review what an agent proposes before approving it, and give write access, once available, only when you need it.

---

## Troubleshooting

| The app reports | Likely cause |
| --- | --- |
| `401 invalid_token` | The token is wrong, expired or revoked, or MCP is off for your account |
| `404` | MCP is turned off for the server |
| `421 invalid_host` | The host name is missing from `MCP_ALLOWED_HOSTS` |
| `403 https_required` | The connection is plain HTTP from another machine |
| `429` | Too many requests, or too many failed sign-in attempts from your address |
| It asks you to sign in with OAuth, or reports a rejected `Authorization` header | The app did not send your token. Check the header holds the token itself, not a placeholder or variable name |
