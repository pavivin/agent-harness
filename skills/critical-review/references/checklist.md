# Critical Review Checklist

Apply to changed lines. Each item: what to look for → minimal fix.

## 1. Intent (description + code's own words)
- Every promise in commit/MR text, docstring, function name, comment has code implementing it. Name says `safe_`/`idempotent`/`atomic`/`bounded`/`fallback` → verify the mechanism exists.
- Promised failure behavior exists for **every** failure class named (timeout AND connect error AND 5xx AND bad payload), not only one.
- Values read but never used (`event_id = event['id']` then ignored) = missing feature.
- Docstring says "never fails" / "returns empty on error" → trace every raise path (gather without per-item handling, uncaught KeyError, raise_for_status).

## 2. Stability
**Timeouts**
- Every outbound call has explicit timeout: `requests`/`httpx` (`timeout=`), gRPC (`timeout=` deadline), Redis (`socket_timeout`, `socket_connect_timeout`), `asyncio.to_thread`/SDK calls (`asyncio.timeout`/`wait_for` + library timeout), subprocess.
- New `httpx.AsyncClient()` without `timeout` → httpx default 5s total, silently shorter/longer than repo setting. Use repo pooled client.
- Per-request `timeout=` must not override the client's tuned `httpx.Timeout` by accident.
- Multi-step operation (load prompt + LLM call + fallback) → one overall deadline.
- Timeout values from settings/constants, not inline magic numbers.

**Retries**
- Only transient errors (connect, timeout, 429, 5xx), bounded attempts, backoff, `reraise=True`, log before sleep. Use repo's tenacity decorator/helper.
- Count worst case: nested retries multiply (tenacity × inner loop × caller retry). Flag >~5 total upstream calls per request.
- Never retry non-idempotent write (POST refund/charge, INCR counter) without idempotency key.
- Never retry a stream after content was yielded to client.
- `except Exception` retry loop without `raise_for_status` → HTTP errors count as success.
- Retry loop exhausts silently → side effect lost with no log/raise.

**Idempotency / consistency**
- Webhook/queue consumers: at-least-once delivery → dedup via DB unique constraint (repo helper), not in-memory or check-then-insert in Python.
- Check-then-insert needs unique index or `on_conflict_do_*`.
- One commit per logical operation via the repo's transaction helper. Commit inside loop = partial state.
- Side effect (external call) vs DB commit ordering: what happens when the call fails after commit, or commit fails after call? If unclear → Question.
- Concurrent writes to same row: version column / `with_for_update` if the diff introduces read-modify-write on money/entitlements.

**Error handling**
- No bare `except:`, no `except Exception: pass`, no log-and-continue for failures that change money/state.
- `logger.exception` (traceback → Sentry) for real errors; `warning` only for recovered ones.
- `raise` not `raise exc`; domain exception, not string-matched messages.
- No `assert` on runtime/external data (stripped under `-O`).

**Async**
- No sync I/O in `async def`: `requests`, sync SDK (GCS, Firebase, kube), `time.sleep`, `socket.getaddrinfo`, file I/O on big files → `asyncio.to_thread` with timeout, or async client.
- `asyncio.gather` over user-sized input → bounded (`Semaphore`, repo setting); decide `return_exceptions` per spec.
- Reuse pooled client; never create client per call.
- Streams closed on every exit path (`aclose()`, `async with`); fire-and-forget tasks keep strong ref and are drained on shutdown.
- `StreamingResponse`: after headers sent, errors must be in-stream events, not `HTTPException`.

**Fallback**
- Fallback path returns the same contract as primary (same model mapping, same fields).
- Fallback triggers on the failure classes the spec names; no `sleep()` before fallback.
- Degraded result (default/stale/empty) instead of 5xx where spec promises it.

## 3. Contracts
- Response/API fields additive only. Rename → keep old field + add new (alias/`data_key`/computed). Removal/rename without new versioned route = BLOCKER.
- Error envelope unchanged (clients branch on it).
- Enum values stored/sent: append only, never renumber or reuse.
- Inbound and third-party payloads validated at the edge (pydantic `model_validate`, marshmallow schema), not `dict['key']`/`cast()`. Parse only needed fields (tolerant reader), strict on types (`list[str]` so `in` isn't substring match).
- LLM/upstream output: `model_validate_json`, never `model_construct`; handle `content is None`.
- Migrations: new columns nullable or with default; indexes `CONCURRENTLY`; no destructive change in same release as code reading it.
- Streaming: never silently empty; relay upstream `finish_reason`; terminate with `[DONE]`.

## 4. Security / PII
- Never log headers, tokens, request bodies with credentials, emails, user texts (log counts/ids instead).
- Secret comparison `hmac.compare_digest`.
- Auth runs before body is logged/processed.
- Sentry: no PII in captured events.

## 5. Performance (only with a nameable hot path)
- Query inside loop (N+1) → one `IN (...)` query or join.
- `x in list` inside loop → `set`/`frozenset`.
- `s = s + part` in loop → `' '.join(parts)`; re-joining/re-parsing accumulated buffer per chunk = O(n²).
- Same payload parsed multiple times → parse once.
- Sequential independent awaits → `asyncio.gather` (bounded).
- Unbounded list materialization of large data → generator/iterator/chunks.
- Redis: `exists` then `get` → just `get`; many calls → pipeline.
- Don't request micro-optimizations or new caches without evidence (profile first). Perf change needs before/after measure + unchanged-behavior test.

## 6. Readability
- One function = one job. Function that validates + queries + mutates + calls external + builds response → MAJOR: name the 2-4 functions to extract (`_save_result`, `_notify`, `_build_response`).
- Soft limit ~30 lines per new function; >80 always flag. Nesting >2 levels → early return / extract.
- Duplicated blocks (primary vs secondary call) → one helper parameterized by the difference.
- Public entry point first, private helpers below. No cross-module calls to `_private` methods.
- Comments: flag comments restating code (`# get the ids`, `# loop over items`, `# Handle refund`). Keep only *why* comments (non-obvious constraint, upstream quirk, ticket link).
- Names state intent; no unused vars (`attempt`), no magic numbers/URLs inline → settings.
- Full type hints on new functions (repo mypy config); no bare `# type: ignore`.
- Imports at module top (unless repo documents exception).

## 7. Tests
- New behavior has tests. Each promised failure path has its own test: duplicate/redelivered event, timeout, fallback, upstream 4xx/5xx, bad payload, partial failure rollback, contract (old field still present).
- Tests assert behavior/outcome, use repo fakes/fixtures (`pytest_httpx`, Fake clients), not deep `mock.patch` of internals.
- Patches target names that still exist (stale monkeypatch = silent no-op).

## Do NOT demand (over-engineering)
- Repository/UoW/domain model for plain CRUD.
- CQRS/read models, message bus, microservices, DI framework.
- New cache, outbox, lock, circuit breaker as a review fix → Questions section.
- Async rewrite of sync code that isn't in an event loop.
- Micro-optimizations off the hot path.
