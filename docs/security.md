# oss-pulse — Security Posture

> What this project protects, what data it handles, where every credential
> lives and when it rotates, what gets logged, and how a security problem
> is reported and disclosed.
>
> Who can access what is in [`access_matrix.md`](access_matrix.md); how agents
> are isolated is in [ADR 0002](adr/0002-agentic-build-out-and-isolated-dev.md);
> what to do in an incident is in [`RUNBOOK.md`](../RUNBOOK.md) §3.4–§3.5.
> This doc doesn't repeat them. It sets the policies they implement.

---

## 1. What we're protecting

All data in this project is public. **Confidentiality of the data isn't the
goal.** The things worth protecting are, in order:

1. **Money.** A leaked credential or a runaway job that runs up a bill.
   Covered by the spending guards in DECISIONS §1 and
   [`cost_model.md`](cost_model.md) §7.
2. **Credentials.** A leaked key lets someone else use our projects or
   impersonate the author (§3).
3. **Integrity of what we publish.** The dashboard should show numbers the
   pipeline computed, and the repo should contain code the author approved:
   protected branches, required reviews, and no agent access to prod
   (ADR 0002 §2–§3).
4. **The people in the data.** Handles in the data are public but
   identifiable; we don't amplify them (§2.2).

## 2. Data classes

### 2.1 Every source and dataset, labelled

| Data | Class | Notes |
|---|---|---|
| GH Archive hourly files | **Public** | GitHub's public events, republished by GH Archive. We don't redistribute them (data contract §3.4). |
| GCS `osp-raw-events-<env>` (Parquet) | Public, derived | Same content, re-encoded. 14-day retention (dev: 7). |
| `raw_gharchive_events`, `stg_events` | Public, derived; contains **free text** (§2.3) and **pseudonymous identifiers** (§2.2) | 3-day retention. |
| `fct_events`, `dim_repos`, `stg_repos`, `stg_actors`, `dim_actors` | Public, derived; pseudonymous identifiers | `dim_actors` keeps `actor_login`. |
| `mart_*` tables | Public, aggregate | What the dashboard shows: repo names (which include the owner's handle), never actor logins. |
| `raw_ingest_audit` | Operational | Ingest run metadata: hours, timestamps, counts. |
| Cloud Logging, audit logs | Operational | May contain identities (service-account emails, the author's email). Not public. |
| GitHub Actions logs | **Public** (the repo is public) | Anyone can read CI output: Terraform plans, service-account emails, test output. Never print secrets or `terraform plan` output of secret resources. |
| Credentials (§3) | **Secret** | Never in the repo, in logs, or in Terraform state. |
| Config (project IDs, SA emails, WIF provider name) | Non-secret | Identifiers, not credentials. Fine in GitHub Actions variables and in code. |

There's no payment data, no regulated data, and nothing the project
collects from its own users. The dashboard has no accounts.

### 2.2 Personal data posture

`actor_id` and `actor_login` identify GitHub users. They're public, and
anyone can look them up, but they still point at real people. So:

- **The dashboard never shows an individual actor.** Every chart is an
  aggregate per repo, language or hour. `mart_contributor_concentration`
  reports a Gini coefficient, not who did the work.
- **We don't enrich identities.** No lookups of names, emails, locations or
  profiles, and no joining actors to outside data.
- **Retention limits exposure:** free text and logins leave BigQuery raw
  and staging after 3 days (plus BigQuery's time-travel window), and the
  GCS copy after 14 days. `fct_events` keeps only numeric IDs.
  `dim_actors` keeps `actor_login` indefinitely, because the dimension
  can't be rebuilt without a backfill. Repo names (which start with the
  owner's handle) are kept in `dim_repos` and shown on the dashboard.
- **Removal requests** (someone asks us to drop their data). Deleting rows
  isn't enough: the next build would bring them back from staging, and
  their future events keep arriving. So:
  1. The author adds their `actor_id` to the **`actor_suppressions`** dbt
     seed, and the IDs of repos they own to **`repo_suppressions`**
     (looked up once, at request time). `stg_events` drops every event by
     that actor and every event on those repos (contract §4.2).
  2. The author deletes the actor's existing rows from `dim_actors`,
     `fct_events` and the affected `dim_repos` rows, then rebuilds the
     marts.
  3. The GCS copy and BigQuery's time travel age out on their own within
     14 days. Nothing is purged early.
  4. Log it as a SEV4 runbook entry, without the login. Reply that GH
     Archive is a separate service with its own policy.
  The seeds are the only place a suppressed person is kept, and they hold
  numeric IDs, not handles.

### 2.3 Free text is untrusted input

GH Archive payloads carry text that anyone on GitHub wrote: issue and PR
titles and bodies, comments, release notes, repo names. Treat all of it as
hostile:

- **Never rendered as HTML.** The dashboard shows repo names with
  Streamlit's text and dataframe components, never with
  `unsafe_allow_html=True`.
- **Never executed or interpolated into SQL.** Ingest writes it as data;
  dbt only extracts `payload.action`.
- **Agents don't read payload text into their context** beyond what a task
  needs. That text can carry instructions aimed at AI agents ("ignore your
  previous instructions…"). Test fixtures use synthetic or trimmed payloads.
  When an agent has to look at real payloads, it reads fields it names, and
  treats anything instruction-like as data.

## 3. Credentials: inventory and rotation

DECISIONS §5 is the rule: no secrets in the repo, ever. This is the full
list of credentials that exist, so nothing is missed at rotation time or
during an incident.

| Credential | Lives in | Read by | Rotation | If leaked |
|---|---|---|---|---|
| Author's Google login (Owner, billing) | Author's devices; 2-step verification | Author | — (password manager, 2SV) | Google account recovery; review Cloud Audit Logs |
| Author's GitHub login (repo admin) | Author's devices; 2FA | Author | — | GitHub recovery; review the security log |
| `osp-dashboard-prod` key JSON | Streamlit Community Cloud app secrets **only** | Dashboard | **90 days** | RUNBOOK §3.4; the per-user query quota caps the damage meanwhile |
| Discord webhook URL ([ADR 0007](adr/0007-discord-alerts.md)) | Cloud Monitoring notification channel (feeds the M7 alert-router function via Pub/Sub); GitHub Actions **environment** secret `DISCORD_WEBHOOK_URL` in environment `ci-alerts` (deployment branches: `main`, `build/agentic`); record copy in Secret Manager `osp_discord_webhook_url` | Monitoring (via the router function); CI on protected branches | Yearly, and on leak | RUNBOOK §3.4 (three places) |
| GitHub token for the language lookup (contract §5.7, option A) | Prod Secret Manager `osp_github_token` | The language-lookup job | Yearly (set at creation) | Revoke on GitHub; no repo access to lose |

**Not credentials, deliberately:**
- GitHub Actions → GCP uses Workload Identity Federation. There's no stored
  key, only short-lived tokens (access matrix §2).
- Cloud Run services use their attached identities. There's no key.
- The agent has **no GCP access of its own** ([ADR 0004](adr/0004-no-bot-identities-author-in-the-loop.md)).
  The agent machine holds no `gcloud` login. The author runs every
  builder-side GCP command in Cloud Shell under his own identity.

### 3.1 The dashboard key: the one key file

Streamlit Community Cloud can't use Workload Identity Federation, so the
dashboard needs a service-account key. That's the only key file the project
has (access matrix §6). Its rules:

- **Created by the author in Cloud Shell, pasted into Streamlit's app
  secrets, and deleted from Cloud Shell.** It's never saved to a file on
  any machine. The copy-paste does pass through the local clipboard,
  which is the agent's machine too (the agent runs on the author's own
  Windows account — §5), so the author clears the clipboard and its
  history (Windows: Win+V → Clear all) right after pasting.
- **No copy in Secret Manager.** A copy would be one more place to leak it,
  and nothing would read it, since Streamlit can't. DECISIONS §5 is amended
  to say so.
- **Read-only on `osp_analytics_prod`**, and capped by the 6 GiB
  per-user daily query quota ([`cost_model.md`](cost_model.md) §4.5).
  That dataset also holds `fct_events` and the dimensions, including
  `dim_actors` logins. All of it is public data (§2.1), so a leaked key
  exposes nothing secret; a separate marts-only dataset isn't worth the
  extra moving part.
- **Who can reach it besides the author:** anyone with Write access to the
  GitHub repo can manage the Streamlit app, including its secrets
  (Streamlit's trust model). Under [ADR 0004](adr/0004-no-bot-identities-author-in-the-loop.md)
  there is no bot GitHub account; the author is the only identity on the
  repo, so no other GitHub identity can reach the Streamlit app.
- **Rotated every 90 days:** create the new key, update Streamlit,
  **reboot the app** (which clears `st.cache_data` and the cached client),
  confirm the charts load fresh, then delete the old key. Checking without
  a reboot can pass on cached data, and deleting the old key then breaks
  the dashboard.
- **Automatic expiry, if possible:** `author_setup.md` §2.1 tests whether
  a project without an organization accepts the key-expiry policy
  (`constraints/iam.serviceAccountKeyExpiryHours` = 2160h). If it does,
  prod turns it on at cutover so an unrotated key dies on its own.
  - **Measured 2026-12-01** (dev project, personal Google account, no
    attached organization): **not available.** The Org Policy API isn't
    enabled by default, and enabling it would do nothing — org policies
    require an organization, which personal Google accounts don't
    have ([ADR 0005](adr/0005-personal-google-account.md)). So the
    dashboard key's rotation discipline rests entirely on the manual
    90-day schedule above; there is no automatic expiry backstop. Flag
    for re-measurement at prod cutover; if prod can't accept the
    constraint either, the 90-day rotation becomes the only guard and
    should probably move to a calendar reminder.

### 3.2 The GitHub token for the language lookup

The usage shape is pinned by
[ADR 0006](adr/0006-language-lookup.md) §1 (weekly, by
`osp-language-prod`). This section covers the token itself: who issues
it, where it lives, rotation, and its dev posture.

Contract §8 left open which account issues it. Decision:
- **The author's GitHub account issues it,** as a fine-grained token with
  **no repository permissions**. Every GitHub token can read public
  repositories, which is all the lookup needs. (ADR 0004 eliminated the
  bot GitHub account; the author's token is the only option.)
- **Expiry: one year.** A leak exposes nothing beyond read access to public
  data and the rate limit.
- **It lives in prod Secret Manager only.** The lookup job is the only
  reader; access matrix §4 gains one `secretAccessor` row when the job
  lands.
- **Dev never uses it.** Dev has no Secret Manager. Dev tests use recorded
  API responses as fixtures, plus unauthenticated calls (60/hour) for a
  live smoke check.

### 3.3 Terraform state

Terraform never holds a secret value. Secrets exist in Terraform as empty
shells, and values are added by hand (architecture §2). The Discord channel
stays outside Terraform for the same reason (access matrix §4). State is
still treated as sensitive, because it lists every resource and identity.
It lives in the versioned `osp-terraform-state` bucket, readable only by
the plan and apply identities and the author.

### 3.4 Making sure rotations happen

Three credentials expire or rotate by hand, and nothing reminds anyone
automatically. ([ADR 0004](adr/0004-no-bot-identities-author-in-the-loop.md)
removed the bot GitHub token.) So:
- **At each milestone review** (and monthly after v1), the author checks:
  - the dashboard key's age:
    `gcloud iam service-accounts keys list --iam-account=osp-dashboard-prod@… --managed-by=user`;
  - the language token's expiry date, in GitHub settings;
  - the Discord webhook's last rotation date in the Secret Manager record.
- GitHub's expiry email for the language token goes to the author's
  inbox directly (the token is in the author's account).

## 4. Audit logging

| Log | Default | Our setting | Retention | Cost |
|---|---|---|---|---|
| Admin Activity (who changed IAM, created resources, changed config) | Always on; can't be disabled | — | 400 days | Free |
| BigQuery Data Access (who ran which query) | On by default; can't be disabled | — | 30 days (`_Default` bucket) | Counts toward the free 50 GiB; negligible at our query volume |
| Secret Manager Data Access (who read a secret) | Off | **On, prod only** (`DATA_READ`) | 30 days | A few entries a day; within the free 50 GiB |
| Other services' Data Access (GCS object reads, Cloud Run) | Off | Off | — | Would add volume without answering a question we have |
| GitHub | Account security log for the author | — | GitHub's default | Free |

**When someone looks at them:**
- During any SEV1 (RUNBOOK §3.4 step 3, §3.5 step 5). To tell a leaked
  dashboard key's use apart from the dashboard's own, filter on the key
  ID (`protoPayload.authenticationInfo.serviceAccountKeyName`). Data
  Access logs keep 30 days, shorter than the 90-day rotation, so check
  soon after a suspected leak.
- At each milestone review: a quick check of Admin Activity for IAM
  changes not made by Terraform or the author, in both projects.
- Drift between IAM and the access matrix is caught by `terraform plan`
  and the B11 matrix-diff check, not by reading logs.

## 5. Known risk: the agent works on the author's machine

The agent runs on the author's own Windows account (author_setup front
matter). Under [ADR 0004](adr/0004-no-bot-identities-author-in-the-loop.md)
the author's GCP login is never on the agent machine (he uses Cloud
Shell for every GCP action); his GitHub login IS there, as it was
before ADR 0002, and `main`'s required-approval rule is what limits
blast radius. The author's **browser** sessions on the same account
are still logged in to the Cloud Console and GitHub. An agent misled by
injected text (§2.3) can't use them through any tool it has today, but
nothing in the operating system stops a program running as that user from
reaching them. ADR 0002 already names the fix if this ever matters more:
a separate Windows user for agent work. Until then:
- The agent has no browser-automation tools enabled in its sessions.
- The author signs out of the Cloud Console when not using it.

## 6. Supply chain

The parts of the pipeline we didn't write:

- **Python dependencies** are locked in `uv.lock` with hashes. Upgrades are
  PRs, never ad-hoc.
- **GitHub Actions** are pinned to a full commit SHA, not a tag, because a
  tag can be moved to point at different code. Enforced by the repo
  setting that requires SHA-pinned actions (author_setup §1.4).
  Dependabot version updates for `github-actions` keep the pins current.
- **pre-commit hooks** are pinned to commit SHAs (`pre-commit autoupdate
  --freeze`), for the same reason.
- **dbt packages** are pinned to exact versions in `packages.yml`, with
  `package-lock.yml` committed.
- **gitleaks** runs in pre-commit and in CI (DECISIONS §5).
- **`pull_request_target` is banned** (access matrix §6).
- **Dependabot alerts and secret-scanning push protection** are turned on
  in the repo settings (author action; see §7).

## 7. Reporting and disclosure

The repo is public, so anyone may find a problem.

- **Reporting:** a root-level `SECURITY.md` asks reporters to use GitHub's
  **private vulnerability reporting** rather than a public issue. The
  author turns that on in the repo settings (`docs/author_setup.md` §1.4).
- **Response:** the author aims to acknowledge within 7 days. There's no
  SLA; this is a solo project.
- **Disclosure:**
  - Every security incident gets a blameless RUNBOOK Part 2 entry. That
    file is public, so an entry leaves out live secrets, the reporter's
    identity unless they want credit, and actor logins.
  - A vulnerability in our code is fixed first, then described in a GitHub
    Security Advisory on the repo.
  - Anything that affects someone else (GitHub, GH Archive, a dependency)
    is reported privately to them first.
- **There's no one else to notify.** The project has no users' data, and
  the dashboard has no accounts.

## 8. Review date

Review alongside ADR 0002 at cutover, and then yearly. Also review when a
new credential is added, or after any SEV1.

## 9. Change log

| Date | Change |
|---|---|
| 2026-11-18 | Initial version (A12). Data classes, personal data posture, untrusted free text, credential inventory and rotation, dashboard-key policy (reconciles DECISIONS §5), language-lookup token decision (contract §8), audit logging, supply chain, reporting and disclosure. |
| 2026-11-18 | Review fixes: bot web login and Streamlit's write-access trust model (§3.1); removal requests now use a suppression list (§2.2); dashboard's real read scope; Slack webhook moved to an environment secret; language token issued by the author, dev never uses it; rotation tracking (§3.4); known risk of sharing the author's machine (§4.1); supply-chain pins enforced; GitHub Actions logs are public. |
| 2026-11-20 | [ADR 0004](adr/0004-no-bot-identities-author-in-the-loop.md): §3 credential inventory drops the bot Google login, bot GitHub password/2FA, and bot classic token rows. §3.1 Streamlit trust-model paragraph rewritten (no bot GitHub identity to reach the app). §3.2 language token: author is the only option. §3.4 drops the bot-token rotation and bot-Gmail forwarding. §4 GitHub audit row covers the author only. §5 updated: no GCP login on the agent machine; GitHub login still there, limited by `main`'s approval rule. |
| 2026-12-01 | §3.1: `iam.serviceAccountKeyExpiryHours` org policy measured unavailable on dev (personal Google account, no attached organization — [ADR 0005](adr/0005-personal-google-account.md)). Dashboard key's 90-day manual rotation is the only expiry guard until re-measurement at prod cutover. |
| 2026-12-07 | §3.2 cross-references [ADR 0006](adr/0006-language-lookup.md) for the token's usage shape (weekly, `osp-language-prod`). Token policy itself unchanged. |
| 2026-12-07 | Applied [ADR 0007](adr/0007-discord-alerts.md): §3 credential inventory row renamed Slack → Discord; same three storage locations (Monitoring notification channel, GitHub Actions `ci-alerts` env secret, Secret Manager record copy). The M7 alert-router function is a new reader surface; §3.4 rotation procedure stays "three places." |
