## 1. Retry advice

- [x] 1.1 Add `needs_client_retry_hint` and `with_client_retry_hint` beside
  `sanitize_public_error_detail` in `app/core/errors.py`, with
  `CLIENT_RETRY_AFTER_SECONDS = 5`.
- [x] 1.2 Apply the hint where terminal stream errors are sanitized for the
  client: `_sanitize_public_stream_error_payload` (HTTP/SSE and HTTP bridge),
  `_sanitize_public_websocket_event_payload` and
  `_wrapped_websocket_error_event` (WebSocket).
- [x] 1.3 Add `Retry-After` in `_logged_error_json_response`, after any
  upstream `Retry-After` the caller already copied.

## 2. Verification

- [x] 2.1 Route regressions for HTTP/SSE `response.failed` and `error`, HTTP
  503 and 429 startup rejections, preserved upstream advice, and the
  usage-limit exclusion (`tests/integration/test_proxy_client_retry_hint.py`).
- [x] 2.2 HTTP bridge and WebSocket regressions for a surfaced
  `server_is_overloaded`.
- [x] 2.3 Run changed-file Ruff, `ty`, and strict OpenSpec validation.
