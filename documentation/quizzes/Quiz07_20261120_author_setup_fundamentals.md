# Quiz for Session 07 — Author Setup Fundamentals

**Date:** 2026-11-20
**Status:** Drafted. Grading deferred to Session 08 (session ended before interactive grading was possible).

**Topics from ELI5 walkthroughs this session:**

1. GCP projects as billing-and-access boundaries
2. Cloud billing — why alerts aren't caps
3. BigQuery scan quotas
4. Git branches
5. Branch protection rulesets
6. Separate human vs. bot identities
7. GitHub Environments
8. Webhooks
9. Deploying a Cloud Function
10. Pub/Sub topics and event triggers
11. Incident drills
12. Workload Identity Federation
13. Required vs. advisory CI checks
14. `.claude/settings.json` deny rules

How Session 08 should run this: ask each question in order, let the
author answer in chat *before* revealing the pre-drafted reference below,
grade right/partial/wrong, log the grade and any gap note under each
question, then reveal the reference. The references live in a separate
answer-key section at the bottom so the author doesn't see them while
answering.

---

## Q1 (billing)

A teammate sets a Google Cloud budget alert at $20 and tells you
"spending is now capped at $20." Why is that wrong, and what is the
actual mechanism that would cap spending to roughly $20?

**My answer:**
**Grade:**
**Gap:**

---

## Q2 (BigQuery quotas)

BigQuery pricing is based on bytes scanned per query. If you set a
project-level "Query usage per day" quota of 10 GiB, and today's queries
have already scanned 9 GiB, what happens to the next query that would
scan 4 GiB? Specifically — does Google refuse it before running, run it
and bill you for the overage, or run it and warn you? Why does *that*
behavior make the quota a cap rather than a warning?

**My answer:**
**Grade:**
**Gap:**

---

## Q3 (rulesets — required vs. advisory)

Your repo has a CI check called `red-proof` that runs on every PR and
reports pass or fail. A contributor opens a PR; `red-proof` fails
(reports red); the contributor clicks "Merge". It succeeds. Nothing is
broken about the check itself — what's the configuration gap, and what
specifically has to change to close it?

**My answer:**
**Grade:**
**Gap:**

---

## Q4 (identity separation)

Your automation needs to open PRs on GitHub and query a cloud database.
Rather than running it as yourself, you give it its own user account.
Setting aside audit-trail niceness, what's one concrete bad outcome
*identity separation prevents* that a shared identity doesn't, and
why?

**My answer:**
**Grade:**
**Gap:**

---

## Q5 (webhooks)

A webhook is often described as "a URL that triggers something when you
POST to it." If I sent you a webhook URL for a Slack channel in an email
and that email got forwarded to a stranger, what could they do, and why
is "Slack will know it's not you" not a defense?

**My answer:**
**Grade:**
**Gap:**

---

## Q6 (Pub/Sub trigger flow)

A cost-cap system has three parts: (a) a budget set at $2, (b) a Pub/Sub
topic, and (c) a function that unlinks billing. Walk through, in order,
exactly what happens from "spending crosses $2" to "billing is unlinked."
Name what each part sends to the next and what triggers the function
to run.

**My answer:**
**Grade:**
**Gap:**

---

## Q7 (drills vs. real incidents)

Why would an engineer deliberately send a fake "over budget" message to
their own billing kill switch, on purpose, in a system that's working
fine? Give a specific thing you learn from a drill that you *can't*
learn from reading the kill-switch code or its unit tests.

**My answer:**
**Grade:**
**Gap:**

---

## Q8 (WIF — why not a key file)

For years the standard way to let GitHub Actions talk to GCP was to
download a service-account key (a JSON file with a credential in it) and
paste it into GitHub as a secret. Workload Identity Federation replaces
that with short-lived tokens. Setting aside convenience, what *specific*
risk does the key-file approach have that WIF doesn't, and what makes
WIF's tokens safer even if an attacker observes one in flight?

**My answer:**
**Grade:**
**Gap:**

---

## Q9 (deny-rule self-reference)

A configuration file lists tools the agent is not allowed to use. One
rule in the file is `deny edits to this file itself`. Why is that rule
specifically required — i.e., what's the failure mode if you include
every other deny rule but omit *that* one? Answer in terms of what the
agent could do, not in terms of trust.

**My answer:**
**Grade:**
**Gap:**

---

## Q10 (branch protection — bypass)

A `protect-main` ruleset requires PR + 1 approval + Code Owners review,
and its bypass list contains "Repository admin → For pull requests
only." The repo has two collaborators: you (Admin) and a bot (Write).
Which of these can merge a PR into `main` without a second human
approval, and which cannot? Why?

**My answer:**
**Grade:**
**Gap:**

---

---

## Reference answers (keep hidden from the author until they commit each answer)

### Q1 reference
Budget alerts in GCP are notifications only — they send email (or publish
to Pub/Sub) when spending crosses a threshold, but Google keeps billing
your card. Spend can overshoot the alert amount freely until *you* act on
the email. The actual cap is a **billing kill switch**: the budget's
Pub/Sub notification triggers a function that calls the Billing API to
unlink billing from the project, which physically stops every billable
resource in the project. The cap is not the number in the budget; the cap
is the automation that acts on the budget's message.

### Q2 reference
Google refuses the next query *before it runs*. The query returns a
quota-exceeded error from BigQuery's job API; no bytes are scanned, no
bill is incurred for it. This is what makes it a cap and not a warning —
it changes the behavior of the API, not just the user's email. The
counter resets at midnight Pacific time (the quota's reset period), and
queries can run again. Contrast with budget alerts, which only ever send
messages.

### Q3 reference
The check runs but is not **required** in the branch's ruleset. A check
that merely runs produces a pass/fail visual signal; a check that is
*required* disables the merge button until it passes. The fix is to go
into the ruleset's "Require status checks to pass" rule and add
`red-proof` by name to the list of required checks. Only then is the
merge button mechanically gated on it.

### Q4 reference
If the automation's credentials leak (token stolen from a CI log, a repo,
a workstation), an attacker with the automation's identity can do only
what the automation can do. With identity separation, the automation is
scoped — e.g. Write access to one repo, access to one dev GCP project —
so the blast radius of a leak is limited to those scopes. With a shared
identity, a leak of the automation's token is a leak of the human's full
access: every private repo, every GCP project, every org-admin
permission the human has. Identity separation is a blast-radius cap, not
a trust statement.

### Q5 reference
The webhook URL *is* the credential. Anyone who has the URL can POST to
it and Slack will deliver the message to the channel exactly as if the
legitimate sender had done it — it's an unauthenticated URL that bears
its own authority. "Slack will know it's not you" is wrong because Slack
has no way to tell: the URL is the only thing that proves you're allowed
to post, so possession is authentication. This is why webhook URLs are
stored as secrets, scoped to environments, and rotated when leaked.

### Q6 reference
(a) → (b): the budget is configured with a Pub/Sub notification target.
When accumulated spend crosses $2, GCP's billing service publishes a
message describing the current spend state to the Pub/Sub topic.
(b) → (c): the Pub/Sub topic has the kill-switch function subscribed as
an **event trigger**. When the message lands on the topic, Pub/Sub
invokes the function, passing the message as the event payload.
(c) acts: the function parses the payload, checks the current billing
state via the Cloud Billing API, and if spending is over the cap calls
`projects.updateBillingInfo` to clear the billing account from the
project. That API call is what physically unlinks billing; everything
billable in the project halts.

### Q7 reference
Drills exercise integration — the glue between parts that unit tests
don't touch. Specific things you learn only from a drill include:
whether the Pub/Sub subscription is actually wired to the function
(code can be perfect but the trigger misconfigured); whether the
function's service account actually holds `billing.resourceManager` or
whatever the exact billing-unlink permission is (IAM mistakes don't
show in unit tests); whether the message schema GCP publishes matches
what the function parses (real messages, not fixtures); and how long
end-to-end latency is in practice between "over budget" and "billing
off" (relevant to how much overspend is possible). A drill turns an
assumption into a measurement.

### Q8 reference
A service-account key is a *bearer credential* — anyone holding the
file can impersonate the service account from anywhere, forever (until
revoked). If it leaks into a CI log, a repo, a workstation backup,
etc., the leaker has permanent GCP access. WIF tokens are short-lived
(typically 1 hour), minted per workflow run, bound to claims the
provider verifies ("this token represents GitHub Actions running on
repo X, workflow Y, commit Z"), and never persist in the repo or
GitHub as a credential. An attacker who captures one in flight has at
most an hour and only within whatever scope the claim encodes — and
they can't mint a new one because they aren't GitHub. The key
property is **no long-lived secret anywhere**.

### Q9 reference
Without a deny on editing the file itself, the agent could rewrite the
deny list — removing any other rule it finds inconvenient — and then
proceed with the previously-forbidden action under a version of the
settings file that no longer forbids it. Every other deny rule is only
as strong as the rule that prevents the file from being edited. It's
the only self-stabilizing rule; omitting it makes the whole list
equivalent to "the agent chooses its own permissions."

### Q10 reference
**You (Admin)** can merge your own PRs into `main` without a second
approval — the bypass list applies the Admin role "For pull requests
only," which means PR approval requirements (including Code Owners) are
waived for you on a PR merge, but the force-push and deletion blocks
still apply. **The bot (Write)** cannot: it's not in the bypass list,
so it must satisfy the full gate — passing checks, 1 approval, Code
Owners approval. In practice the bot opens a PR and waits for you to
approve and merge it.
