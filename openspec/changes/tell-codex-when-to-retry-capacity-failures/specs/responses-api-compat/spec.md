# responses-api-compat Delta

## ADDED Requirements

### Requirement: Surfaced capacity failures tell the client when to retry

When codex-lb surfaces a Responses failure with error code
`server_is_overloaded` or `policy_capacity_unavailable`, or with HTTP or event
status 429, it MUST include retry advice of 5 seconds unless the failure is a
spent usage limit or quota. An HTTP error MUST carry it as a `Retry-After`
header; a streamed terminal `response.failed` or `error` event MUST carry it as
`error.headers["retry-after"]`. No other field MAY change.

#### Scenario: Streamed capacity failure carries retry advice

- **WHEN** upstream fails a streamed turn with `response.failed` whose error
  code is `server_is_overloaded`
- **THEN** the client receives that `response.failed` with
  `error.headers["retry-after"] = "5"`
- **AND** the error code and message are unchanged

#### Scenario: HTTP bridge and WebSocket capacity errors carry retry advice

- **WHEN** an HTTP bridge or WebSocket Responses turn ends with an upstream
  `error` event whose code is `server_is_overloaded`
- **THEN** the client receives that event with
  `error.headers["retry-after"] = "5"`

#### Scenario: Surfaced HTTP capacity rejection carries Retry-After

- **WHEN** every attempted account rejects a streaming request with HTTP 503
  `server_is_overloaded`, or with an HTTP 429 that is not a spent usage limit or
  quota, and codex-lb surfaces that rejection as an HTTP error
- **THEN** the response carries `Retry-After: 5`

#### Scenario: Other failures are unchanged

- **WHEN** a streamed `response.failed` carries an error code such as
  `server_error`
- **THEN** the client receives the error without added `headers`

### Requirement: Upstream retry advice wins over the default

When the surfaced failure already carries retry advice, codex-lb MUST keep it
unchanged: a `Retry-After` copied under "Propagated upstream rate limits
preserve Retry-After", or a `retry-after` entry of any letter case in
`error.headers`.

#### Scenario: Upstream retry advice in the event is kept

- **WHEN** the upstream capacity `response.failed` already carries
  `error.headers` with `Retry-After: 2`
- **THEN** the client receives `error.headers` unchanged

#### Scenario: Upstream Retry-After on an HTTP capacity rejection is kept

- **WHEN** upstream rejects a streaming request with HTTP 503
  `server_is_overloaded` and `Retry-After: 2`
- **THEN** the surfaced response carries `Retry-After: 2`

### Requirement: Spent usage limits get no retry advice

A failure whose error code or type is `usage_limit_reached`,
`usage_not_included`, `insufficient_quota`, or `quota_exceeded`, or whose
message states that the usage limit was reached, MUST NOT gain retry advice
from "Surfaced capacity failures tell the client when to retry".

#### Scenario: Spent usage limit gets no retry advice

- **WHEN** codex-lb surfaces an HTTP 429 whose message states that the usage
  limit has been reached
- **THEN** the response carries no `Retry-After` header
