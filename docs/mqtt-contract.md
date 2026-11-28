# MQTT contract, schema 1

Default base: `doordash/<account>`. No leading slash. The root can contain multiple
topic levels; the account is a stable lowercase alias using letters, digits, `_`
or `-`. Run one publisher for each base. Entity identity is the base topic, not the
container's random `bridge_id`. Changing the root/account creates a new identity;
remove the old integration entry and retained topics when deliberately migrating.

| Suffix | Publisher → subscriber | Retained | Lifetime |
| --- | --- | --- | --- |
| `discovery` | Bridge → HA | Yes | Until replaced or deleted |
| `state` | Bridge → HA | Yes | Absolute `expires_at`; MQTT 5 message expiry |
| `health` | Bridge → HA | Yes | 90 seconds; heartbeat every 30 seconds |
| `availability` | Bridge → HA | Yes | `online`, `offline`; offline LWT |
| `command` | HA → bridge | No | Absolute request deadline |
| `response` | Bridge → HA | No | Same deadline and `request_id` |

All messages except availability are JSON objects with `schema: 1` and `account`.
Timestamps are ISO 8601 with a timezone. QoS is 1; duplicates are expected.

## State and discovery

Discovery adds `root_prefix`, `name`, `bridge_id`, `version`, and `capabilities`.
HA's manifest discovers `doordash/+/discovery`; arbitrary custom roots use manual
configuration. This is native integration discovery, not generic MQTT entity
discovery, so there is one owner for the entities.

State adds `observed_at`, `expires_at`, `bridge_id`, `orders`, `current_order`,
`active_order_count`, `history_partial`, and `history_truncated`. The primary order
is the newest active one, or the latest terminal order when none is active. Every
order has its own observation time. Published order fields are allowlisted: UUID,
status, merchant, pickup/action-required flags, order date, and timing fields.
Raw addresses, item lists, driver details, and payment information are omitted.

A snapshot expires at the earliest applicable discovery/status deadline. Failed
calls do not extend it. HA rejects expired or out-of-order state and health data,
allows at most five seconds of future observation clock skew, and installs a
timer to expire accepted data without another message. Both hosts need accurate
clocks. The original absolute expiry is preserved on reconnect.

Health carries independent liveness, `error_code`, sanitized auth metadata,
`settings`, `read_only: true`, and `commands_enabled`. A live bridge can have stale
order data or an authentication error; those are separate states.

## Commands

```json
{
  "schema": 1,
  "account": "personal",
  "request_id": "66daaa01-2c72-436c-8f69-58f0132dc29a",
  "expires_at": "2026-11-28T20:01:30+00:00",
  "operation": "read",
  "data": {
    "command": "menu",
    "arguments": {"store-id": "123"},
    "purpose": "Show me the menu at this restaurant."
  }
}
```

Operations:

- `read`: allowlisted CLI path/options and relevant user purpose.
- `help`: `data.command` is a permitted path or empty for root help.
- `refresh`: force history/status reads and reset bounded-check counters.
- `configure`: supported integer polling settings; persist before acknowledging.

No arbitrary executable, raw shell, login, token export, order write, cart write,
or credential argument is accepted. Argument values are passed in `--key=value`
form with `shell=False`. Subprocesses are serialized. Deadlines are checked when
requests arrive and before work begins; refresh checks the remaining budget
between service calls. A busy or slow CLI can cause a request timeout.

Responses contain `ok` and either `result` or `error.code`, plus the original
request ID, account and deadline. Raw stderr and credential errors are not sent.
Read results may include account data requested by the caller and are not retained.

Requests use UUIDs and deadlines no more than five minutes ahead; HA uses 90
seconds. A durable journal stores only request IDs, hashes and deadlines. Same
process duplicates receive cached responses. After restart, an already-seen ID
returns `already_processed`; make a fresh read with a new ID if needed. Reusing an
ID with changed contents is a conflict. No commands are retried automatically.

MQTT 5 subscriptions preserve the publisher's RETAIN bit, allowing rejection of
both replayed and live retained commands. A bridge configured for MQTT 3.1.1 is
passive: it publishes status but rejects commands because that protocol cannot
preserve this distinction on live delivery. MQTT 5 expiry complements, rather
than replaces, application deadlines and the HA timer.
