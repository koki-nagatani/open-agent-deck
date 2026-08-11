# Open Agent Deck Raw HID Protocol v1

Status: Draft for implementation

This document defines the provider-neutral USB boundary between the Apache-2.0
Open Agent Deck host and independently distributed device firmware. It does
not contain QMK-derived code.

## Transport

Version 1 uses QMK Raw HID. Every report in either direction is exactly 32
bytes, matching QMK's current `RAW_EPSIZE`. QMK's default Raw HID Usage Page is
`0xFF60` and its default Usage ID is `0x61`.

The USB vendor ID, product ID, serial number, and product string are firmware
distribution metadata, not protocol constants. The host matches a configured
vendor ID, product ID, Raw HID Usage Page, and Usage ID. A configured serial
number is also required when more than one matching interface is present.
Product strings and transient operating-system device paths are diagnostic, not
stable identity. If multiple interfaces match and no configured serial uniquely
selects one, the host rejects the ambiguity and requires explicit user
selection; it must not open the first match. Firmware distributions should
provide a stable unique USB serial when the hardware permits it.

Some host HID libraries require a leading report-ID byte when writing. That
transport-specific byte is `0x00` and is not part of the 32-byte protocol report
defined here.

## Report layout

| Byte | Size | Field | Value |
| ---: | ---: | --- | --- |
| 0 | 1 | Magic 0 | `0x4F` (`O`) |
| 1 | 1 | Magic 1 | `0x41` (`A`) |
| 2 | 1 | Protocol major | `0x01` |
| 3 | 1 | Message type | See below |
| 4 | 1 | Sequence | Request identifier, wrapping at 255 |
| 5 | 1 | Payload length | `0` through `24` |
| 6 | 1 | Flags | Bit 0 is `ACK_REQUIRED` |
| 7 | 1 | Reserved | Sender writes zero |
| 8 | 24 | Payload | Message payload followed by zero padding |

Multi-byte integers are unsigned and little-endian. Senders must zero unused
payload bytes and all reserved fields. Receivers must validate magic, major
version, payload length, message-specific length, and enum ranges before
changing device state. Receivers ignore unknown flag bits and reserved bytes so
minor-compatible extensions remain possible.

## Message types

| Type | Name | Direction | Payload length |
| ---: | --- | --- | ---: |
| `0x01` | `GET_INFO` | Host to device | 0 |
| `0x10` | `SET_STATE_SNAPSHOT` | Host to device | 6 |
| `0x11` | `SET_ACTION_FEEDBACK` | Host to device | 1 |
| `0x12` | `SET_CONTROL_PROFILE` | Host to device | 15 |
| `0x13` | `ACTIVATE_CONTROL_PROFILE` | Host to device | 4 |
| `0x14` | `SET_DISPLAY_MODE` | Host to device | 1 |
| `0x15` | `SET_DECISION_MODE` | Host to device | 1 |
| `0x20` | `CONTROL_EVENT` | Device to host | 3 |
| `0x7F` | `ACK` | Device to host | 2 |
| `0x81` | `INFO` | Device to host | 8 |

Unassigned message types `0x21` through `0x3F` remain reserved for future
device-to-host semantic input.

### GET_INFO and INFO

After opening a device, the host sends `GET_INFO`. The device replies with
`INFO`, copying the request sequence into the response header.

`INFO` payload:

| Payload byte | Field |
| ---: | --- |
| 0 | Protocol minor (`5` for this draft) |
| 1 | Firmware major |
| 2 | Firmware minor |
| 3 | Firmware patch |
| 4 | Agent slot count (`5`) |
| 5 | Reserved, zero |
| 6–7 | Capability bits |

Capability bit 0 means that `SET_STATE_SNAPSHOT` is supported, bit 1 means that
`SET_ACTION_FEEDBACK` is supported, bit 2 enables control profiles and
semantic `CONTROL_EVENT` input, bit 3 enables the explicit standby display
command, and bit 4 enables decision-mode LED presentation. Other bits are reserved. Firmware version
numbers describe the firmware release and do not change protocol compatibility
rules.

The host proceeds only when the protocol major is 1, the reported slot count is
5, and capability bit 0 is set. It may accept a newer protocol minor after
ignoring capabilities it does not understand.

### SET_STATE_SNAPSHOT

This command atomically replaces the complete LED-facing Agent state. Its
header must set `ACK_REQUIRED`.

| Payload byte | Field | Allowed values |
| ---: | --- | --- |
| 0 | Selected slot | `0` for none, otherwise `1`–`5` |
| 1 | Agent 1 state | State enum below |
| 2 | Agent 2 state | State enum below |
| 3 | Agent 3 state | State enum below |
| 4 | Agent 4 state | State enum below |
| 5 | Agent 5 state | State enum below |

State enum:

| Value | State |
| ---: | --- |
| `0x00` | `OFF` |
| `0x01` | `IDLE` |
| `0x02` | `RUNNING` |
| `0x03` | `NEEDS_INPUT` |
| `0x04` | `NEEDS_APPROVAL` |
| `0x05` | `COMPLETED` |
| `0x06` | `ERROR` |
| `0x07` | `INTERRUPTED` |

Firmware maps these logical values to its physical LED indices, colors, and
animations. The host never sends an LED index or provider-specific state.

The device validates the entire snapshot before applying it, applies it as one
transition, and then sends `ACK`. Invalid snapshots must leave the previous
display unchanged.

### SET_ACTION_FEEDBACK

This legacy optional command requests brief visual feedback for a binary
decision. The attention-only provider-hook design does not send it. Its header
must set `ACK_REQUIRED`, and capability bit 1 must have
been advertised by `INFO`.

| Payload byte | Value | Meaning |
| ---: | ---: | --- |
| 0 | `0x01` | `ACCEPTED` |
| 0 | `0x02` | `REJECTED` |

These values are semantic outcomes, not physical LED indices. Firmware chooses
the appropriate control and animation for its hardware. Feedback is transient:
the host sends it only on a live connection, does not replay it after a
disconnect, and continues to use snapshots as the authoritative persistent
display state.

### SET_DISPLAY_MODE

This optional command switches the device-owned presentation without changing
the last Agent snapshot. Its header must set `ACK_REQUIRED`, and capability bit
3 must have been advertised by `INFO`.

| Payload byte | Value | Meaning |
| ---: | ---: | --- |
| 0 | `0x00` | `ACTIVE`; render the last Agent snapshot |
| 0 | `0x01` | `STANDBY`; return reserved controls to device RGB/layers |

The host sends `STANDBY` during graceful shutdown. Firmware cancels transient
approval attention and action feedback, then returns its reserved Agent and
action controls to the device's normal RGB effect and layer color. Firmware starts in standby,
so the controls match the rest of the keyboard before the first Host
connection. A subsequent state snapshot implicitly returns the display to
`ACTIVE`. Older devices without the capability receive the legacy
unselected/all-`OFF` snapshot instead.

### SET_DECISION_MODE

This optional command changes the contextual presentation of F18–F20. Its
header must set `ACK_REQUIRED`, and capability bit 4 must have been advertised.

| Payload byte | Value | Meaning |
| ---: | ---: | --- |
| 0 | `0x00` | `INACTIVE`; no navigation decision is available |
| 0 | `0x01` | `NAVIGATION`; show cancel/back/confirm controls |

For a selected `NEEDS_APPROVAL` Agent, F19 is red and F20 green for visible
provider-UI reject/accept shortcuts. Navigation mode additionally lights F18
amber and changes F20 to generic Enter while F19 remains Escape. These controls
operate the provider's visible native UI and never represent a blind Hook
decision. Standby always clears navigation mode.

### ACK

`ACK` copies the request sequence into its header.

| Payload byte | Field |
| ---: | --- |
| 0 | Acknowledged request message type |
| 1 | Status |

Status values:

| Value | Meaning |
| ---: | --- |
| `0x00` | Applied successfully |
| `0x01` | Reserved; must not be sent in version 1 |
| `0x02` | Unsupported message type |
| `0x03` | Invalid payload length |
| `0x04` | Invalid payload value |
| `0x05` | Device error; state was not applied |

An error ACK is sent when the request can be identified well enough to recover
its sequence and message type. Malformed reports without valid magic are
silently ignored. A report with an unsupported protocol major is also silently
ignored: an ACK framed with either side's major cannot be assumed parseable by
the other version.

### Semantic control profiles

When capability bit 2 is present, the host may stage `SET_CONTROL_PROFILE`
messages and atomically enable the complete generation with
`ACTIVATE_CONTROL_PROFILE`. A control profile payload contains generation,
profile ID, QMK keycode (little-endian), semantic action, disconnected behavior,
LED index, available RGB, feedback RGB, and feedback duration in milliseconds.
The two disconnected behaviors are `0` (normal Keyboard HID) and `1` (no-op).
Current semantic actions are Agent selections `0x01`–`0x05`, decision confirm
`0x10`, decision back `0x11`, and decision-mode toggle `0x12`. Host configuration
continues to accept the former `approval.accept` and `approval.reject` names as
compatibility aliases, but new configuration uses `decision.confirm` and
`decision.back`.

Activation contains generation, expected profile count, and a 500–10000 ms
lease. Firmware applies it only when IDs `0` through count minus one have all
been staged for that generation. The host renews the lease before half its
duration. While the lease is live, a matched key is removed from Keyboard HID
and emitted as `CONTROL_EVENT`; after expiry the configured disconnected
behavior applies. This prevents a crashed bridge from permanently capturing
ordinary fallback keys.

`CONTROL_EVENT` contains semantic action, `0`/`1` released/pressed, and a
wrapping event sequence. Host actions run only for pressed events. Device input
may arrive while the host is waiting for an ACK, so hosts must retain such
events rather than discard them.

## Connection and recovery

1. The host discovers a specifically configured device identity and Raw HID
   interface.
2. The host sends `GET_INFO` and validates `INFO`.
3. When supported, the host stages and activates its complete control profile.
4. The host sends its complete current `SET_STATE_SNAPSHOT`.
5. Further selection or state changes send another complete snapshot while the
   host renews the control lease.
6. After disconnect/reconnect, the host repeats the handshake, profile, and
   snapshot.
7. On graceful shutdown, the host requests `STANDBY` when supported before
   closing the interface.

The host allows one response-bearing request in flight. It waits 500 ms for the
matching `INFO` or `ACK` and makes at most three attempts in total, retransmitting
the identical report with the same sequence. After the third timeout it closes
the interface, reports the device unavailable, and returns to discovery. Device
discovery retries use exponential backoff starting at one second and capped at
30 seconds; a successful handshake resets the backoff.

For retry handling, a duplicate is an identical complete request report that is
also the most recently handled request and arrives within five seconds. The
device returns the cached response without applying a second visible
transition. A report with the same sequence but different bytes is a new
request. This rule remains unambiguous when the 8-bit sequence wraps. Sequence
values are correlation identifiers, not authentication or replay protection.

USB devices and their reports are untrusted input. Host and firmware must bound
all indices and lengths and must not use report data as shell commands, file
paths, or format strings.

## Versioning

Compatible additions increment the protocol minor returned by `INFO` and use
new capability bits or message types. Existing field meanings do not change.
An incompatible header or semantic change requires a new protocol major.

The firmware release must identify the protocol major/minor it implements. The
host should report version and capability mismatches without modifying the last
known Agent state.

## Conformance vectors

Each line below is one complete 32-byte report encoded as 64 hexadecimal
characters. Implementations should use these as cross-language fixtures.

`GET_INFO`, sequence 42:

```text
4f4101012a000000000000000000000000000000000000000000000000000000
```

`INFO`, sequence 42, protocol 1.5, firmware 0.3.5, five slots, all five
capabilities:

```text
4f4101812a0800000500030505001f0000000000000000000000000000000000
```

`SET_STATE_SNAPSHOT`, sequence 43, selected slot 3, states `OFF`, `IDLE`,
`RUNNING`, `NEEDS_APPROVAL`, `COMPLETED`:

```text
4f4101102b060100030001020405000000000000000000000000000000000000
```

Successful `ACK` for that snapshot:

```text
4f41017f2b020000100000000000000000000000000000000000000000000000
```

`SET_ACTION_FEEDBACK`, sequence 44, `ACCEPTED`:

```text
4f4101112c010100010000000000000000000000000000000000000000000000
```

Successful `ACK` for that feedback:

```text
4f41017f2c020000110000000000000000000000000000000000000000000000
```

`SET_DISPLAY_MODE`, sequence 47, `STANDBY`:

```text
4f4101142f010100010000000000000000000000000000000000000000000000
```

`SET_DECISION_MODE`, sequence 48, `NAVIGATION`:

```text
4f41011530010100010000000000000000000000000000000000000000000000
```

`SET_CONTROL_PROFILE`, sequence 45, generation 7, ID 6, F20/accept/no-op,
LED 17, green available color, `#12ab34` feedback, 450 ms:

```text
4f4101122d0f010007066f0010011100ff0012ab34c201000000000000000000
```

`ACTIVATE_CONTROL_PROFILE`, sequence 46, generation 7, seven profiles,
3000 ms lease:

```text
4f4101132e0401000707b80b0000000000000000000000000000000000000000
```

Pressed decision-confirm `CONTROL_EVENT`, event sequence 42:

```text
4f4101206303000010012a000000000000000000000000000000000000000000
```

## Reference

- [QMK Raw HID documentation](https://docs.qmk.fm/features/rawhid)
