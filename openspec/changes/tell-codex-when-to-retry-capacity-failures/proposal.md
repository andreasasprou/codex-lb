## Why

Codex CLI fails a turn at once when codex-lb surfaces a model-capacity failure
or a rate-limit 429 without telling it when to retry.

Codex CLI classifies `server_is_overloaded` ("Selected model is at capacity"),
`policy_capacity_unavailable`, and an HTTP 429 that is not a spent usage limit
or quota under a server-directed retry policy: it retries inside the turn only
when the failure carries a retry delay, and otherwise ends the turn with the
error. It reads that delay from the `Retry-After` header of an HTTP error, and,
for a streamed terminal event, from `error.headers` of `response.failed` or
`error`, the field upstream itself uses. An SSE `retry:` field is not read.

Today codex-lb relays a terminal capacity `response.failed` or `error` without
`error.headers`, and returns its final HTTP 503 `server_is_overloaded` or HTTP
429 without `Retry-After` unless upstream happened to send one. A capacity
burst that would clear seconds later therefore ends the user's turn.

## What Changes

- A surfaced streamed `response.failed` or `error` whose code is
  `server_is_overloaded` or `policy_capacity_unavailable`, or whose event
  status is 429 and is not a spent usage limit or quota, carries
  `error.headers["retry-after"]`. This applies to HTTP/SSE, HTTP bridge, and
  WebSocket Responses streams.
- A surfaced HTTP error response with one of those codes, or HTTP status 429
  that is not a spent usage limit or quota, carries a `Retry-After` header.
- Upstream retry advice wins: a `Retry-After` already copied from upstream, or
  a `retry-after` already present in `error.headers`, is kept unchanged.
- The default delay is `CLIENT_RETRY_AFTER_SECONDS = 5`, the value the burst
  429 and local-overload paths already use.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `responses-api-compat`: surfaced capacity and rate-limit failures carry
  client retry advice.

## Impact

- Response headers and terminal event payloads only. Account selection,
  retries, failover, and account health are unchanged.
- No schema, migration, or setting. `CLIENT_RETRY_AFTER_SECONDS` is a module
  constant beside `BURST_SURFACE_RETRY_AFTER_SECONDS` and
  `LOCAL_OVERLOAD_RETRY_AFTER_SECONDS`; the `[settings_fields]` ratchet does
  not move.
- Spent usage limits and quotas (`usage_limit_reached`, `usage_not_included`,
  `insufficient_quota`, `quota_exceeded`, or a usage-limit message) get no
  retry advice, so the existing "usage-limit envelope without a `Retry-After`
  header" scenario is unchanged.
- Complements `walk-account-pool-before-surfacing-429`: that change decides
  when a rejection is surfaced; this one makes a surfaced capacity rejection
  retryable by the client.
