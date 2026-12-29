# GitHub integration setup

Two auth paths, both enforced server-side. **Tokens never live on the phone**: a PAT is forwarded
once to the backend's encrypted secret store; a GitHub App uses short-lived installation tokens.

## Option A — GitHub App (recommended, least privilege)

1. GitHub → Settings → Developer settings → **GitHub Apps → New GitHub App**.
2. Permissions (repository): **Contents: Read & write**, **Pull requests: Read & write**,
   **Metadata: Read-only**. (Add Issues/Checks only if you need them.)
3. **Subscribe to events:** none required for this build (webhook ingestion is a future hook;
   `GITHUB_WEBHOOK_SECRET` is reserved in `.env`).
4. Generate a **private key (.pem)** and note the **App ID** and an **installation**:
   install the app on the target org/repos so an installation exists.
5. Configure the backend only:

```ini
# backend/.env
GITHUB_APP_ID=123456
GITHUB_APP_PRIVATE_KEY="-----BEGIN RSA PRIVATE KEY-----\n...\n-----END RSA PRIVATE KEY-----"
```

6. In the app: **GitHub tab → Connect GitHub App**. The backend mints an installation token via
   App JWT auth (`PyGithub` `AppAuth`) — tokens expire automatically; nothing long-lived is stored.

## Option B — Personal access token (PAT)

1. GitHub → Settings → Developer settings → **Fine-grained tokens**, scoped to specific repos with
   Contents + Pull requests read/write. Classic `repo` scope works too but is broader — prefer fine-grained.
2. In the app: **GitHub tab → paste token → Connect PAT**. It is stored only in the backend secret
   store (`data/secrets/`, obfuscated at rest with an `APP_SECRET`-derived key; mount a real KMS in
   production) and is **never returned** by any API response.

Rotating/revoking: revoke in GitHub, then reconnect. To remove server-side: delete
`data/secrets/github_pat_<user>.json` or `DELETE` via a future admin endpoint.

## What the agent may do (all approval-gated)

Tools: `github_list_repositories`, `github_read_file`, `github_create_branch`,
`github_commit_file`, `github_create_pull_request`, `github_list_pull_requests`.
Branch creation, commits and PR creation are externally visible: they stop at the approval gate
(**Agent** tab) until you approve. Read operations run immediately.

## REST equivalents

`POST /github/connect`, `GET /github/repositories`, `GET /github/file?repo=&path=&ref=`,
`POST /github/branch`, `POST /github/commit`, `POST /github/pull-request`,
`GET /github/pull-requests?repo=&state=` — mutation endpoints require `approved=true`, which the
API only honours after the in-app approval flow (direct API callers are trusted backend clients).
