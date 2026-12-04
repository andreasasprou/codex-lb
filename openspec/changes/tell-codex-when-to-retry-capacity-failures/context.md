# Context

## How Codex CLI decides to retry

Checked against `openai/codex` tag `rust-v0.173.0` (the latest release on
2026-12-02). `rust-v0.171.0` reads `response.failed`, WebSocket `error` and
HTTP retry advice the same way; reading `error.headers` from a statusless SSE
`error` event (`parse_error_event`) arrived in `rust-v0.172.0`.

- `codex-rs/protocol/src/error.rs`, `CodexErr::retry_policy`:
  `ServerOverloaded`, `PolicyCapacityUnavailable` and `RetryLimit` use
  `RetryPolicy::ServerDirected`, whose `retry_delay` is
  `self.server_retry_delay()`, which is `None` without server advice.
- `codex-rs/core/src/responses_retry.rs`: `err.retry_delay(..)` returning
  `None` returns the error, which ends the turn.
- `codex-rs/codex-api/src/sse/responses_error.rs`: `parse_failed_response`
  reads `response.error.headers` for `response.failed`; `parse_error_event`
  reads `error.headers`, then the event's top-level `headers`, for an `error`
  event with code `server_is_overloaded` or `policy_capacity_unavailable`.
  Header names are case-insensitive; the value is delay seconds or an HTTP date.
- `codex-rs/codex-api/src/endpoint/responses_websocket.rs`,
  `map_wrapped_websocket_error_event`: a WebSocket `error` event with a
  `status` becomes an HTTP transport error whose retry delay comes from
  `error.headers` or `headers`.
- `codex-rs/codex-api/src/api_bridge.rs`, `map_api_error`: HTTP 503 with code
  `server_is_overloaded` maps to `ServerOverloaded`, and an HTTP 429 that is
  not `usage_limit_reached`, `usage_not_included` or a quota code maps to
  `RetryLimit`; both take the `Retry-After` response header.
- `codex-rs/model-provider-info/src/lib.rs`: `retry_429: false`, so the
  transport layer never retries a 429 by itself.

`ServerOverloaded` is what Codex shows as "Selected model is at capacity.
Please try a different model."

## Why a default rather than passing nothing

Capacity rejections describe the model, not the account (see
`walk-account-pool-before-surfacing-429`), and usually clear within seconds.
Without advice Codex ends the turn on the first one it sees. Five seconds is
the value codex-lb already uses for the surfaced burst 429
(`BURST_SURFACE_RETRY_AFTER_SECONDS`) and local overload
(`LOCAL_OVERLOAD_RETRY_AFTER_SECONDS`). Codex bounds the number of retries
itself (`stream_max_retries`), so a persistent capacity outage still ends the
turn after a bounded wait.

## Why spent limits are excluded

Codex never retries `usage_limit_reached`, `usage_not_included` or quota
errors, and the canonical pool-exhaustion envelope carries `error.resets_at`
and is specified to have no `Retry-After`. A code-less 429 whose message says
the usage limit was reached is excluded for the same reason: a few seconds
cannot serve it.

## Example

Upstream ends a turn with:

```json
{"type": "response.failed", "response": {"id": "resp_1", "error": {"code": "server_is_overloaded", "message": "Our servers are currently overloaded. Please try again later."}}}
```

The client now receives:

```json
{"type": "response.failed", "response": {"id": "resp_1", "error": {"code": "server_is_overloaded", "message": "Our servers are currently overloaded. Please try again later.", "headers": {"retry-after": "5"}}}}
```

and Codex retries the turn after five seconds instead of ending it.
