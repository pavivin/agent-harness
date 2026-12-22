---
name: investigate
description: Use when investigating a production, staging or dev issue in a backend service (errors, 5xx, latency, hangs, failed deploys, alerts, "why is X broken"). Runs an evidence-first loop over known failures, error tracking, logs, metrics, traces and read-only kubectl, with live repro on dev only, and ends with a write-up.
---

# Investigate a service issue

Evidence first. Every claim in the write-up points to something you saw: an error-tracker
issue, a log line, a metric, a trace, a `kubectl` output or a runbook. No evidence means it is a
hypothesis, and you label it as one.

The examples use Sentry, Grafana (Loki, Prometheus, Tempo) and Kubernetes. Use whatever the
project has, through its MCP server or CLI.

## 0. Pin down the question
Get from the user or the alert: service, environment, the symptom in one sentence, and a time
window in UTC. Keep the window short: start with the 15-60 minutes around the symptom. If the
symptom is happening now and no window is given, use the last 60 minutes and say so. If the
environment is unclear, ask before you query anything, in one message.

For a window more than a few days old, first run one cheap query to confirm the logs and metrics
are still retained. If they are not, say so and ask for a captured artifact (dashboard export,
log dump) instead of spending calls on empty queries.

## The loop
Go through the steps in order. Stop going deeper as soon as the evidence settles the root
cause; go back a step when a new lead appears.

After steps 1 and 2, list 3-5 ranked hypotheses, each with the evidence that would confirm or
rule it out, and use steps 3 and 4 to test them. Show the list to the person before testing; do
not wait if they are away. One plausible idea is not enough: it anchors the search.

### 1. Known failures
Read the runbooks, past incidents and service docs first: many incidents are repeats. Docs can
be stale; prefer live evidence when they disagree, and say so. Do not guess a missing namespace,
cluster or project name: look it up or ask.

### 2. Error tracker
- Unresolved issues for the service and environment in the window, sorted by events or first
  seen. A new issue that starts at the symptom time is a strong lead.
- For the top issue: stack trace, tags (release, environment, host, transaction), first and
  last seen, event count.
- Check whether the first-seen time matches a release.

### 3. Logs, metrics, traces
- **Logs**: always filter by service, environment and cluster. Start with counts or patterns
  before pulling many lines. Keep ranges to 1 h or less and step through.
- **Metrics**: request rate, error rate, latency histograms, in-flight requests, restarts.
  Compare the incident window with the same window a day or a week earlier.
- **Traces**: by `trace_id` from a log line or error event, or search for slow spans.
- Existing dashboards show which queries the team already trusts. Keep links for the write-up.

An empty result does not prove nothing happened: check the labels and ingestion first.

### 4. Kubernetes, read-only
Name the cluster in every command. Never rely on the current context.
```bash
K="kubectl --context <context> -n <namespace>"
$K get deploy,pods -l app=<app>
$K describe pod <pod>
$K logs <pod> --since=30m --tail=200
$K get events --sort-by=.lastTimestamp
```
`logs deploy/<name>` reads one pod only. When the selector matches several pods, read each by name.

Allowed: `get`, `describe`, `logs`, `top`, `events`, `rollout status|history`. Never `exec`,
`cp`, restart, scale, delete or edit. If a fix needs one of those, write the exact command in
the report for a person to run. Never read Secrets.

Look at image tags, restarts, OOMKilled, probe failures and rollout history against the symptom
time. The deployed image tag is the truth; a local checkout may be on another branch.

### 5. Repro, on dev only
Never repro against staging or production. Credentials come from the person's own secret store
and stay in environment variables:
- Never echo or print them, and never use `curl -v`, `--verbose` or `--trace` with an auth header.
- If a variable is not set, or you get a 401 or 403, stop and ask. Do not look for other
  credentials.

### 6. Write-up
```
## <service> <env>: <symptom in one line>
Symptom: what users or alerts saw, since when (UTC), how many affected.
Timeline (UTC):
- HH:MM <event> (<evidence link>)
Evidence:
- Errors: <issue link>, first seen <time>, release <tag>, <count> events
- Logs: <query and link>, <key line, values redacted>
- Metrics: <query and link>, <before vs during>
- Traces: <trace id or link>
- Kube: <command and the relevant output lines>
Root cause: <one paragraph>. Confidence: high | medium | low, and why.
Fix: <what to change, where (repo, file:line if known), who runs it>.
Follow-ups: <alerts, runbook updates, tests>.
Open questions: <what you could not confirm>.
```
Low confidence is a fine answer. Say what evidence would raise it.
