# Test Results

## Development and Manual Testing - December 1, 2026

## Comedy engine

- Successfully tested all five original character personalities and added Ace Rimmer to character validation.
- Generated original, entertaining dialogue.
- Successfully generated one-, two- and three-character exchanges.
- Typical response times were approximately 1-3 seconds.
- Successfully maintained conversation continuity using five previous interactions.
- Successfully generated callbacks to earlier conversations.
- Successfully incorporated Rimmer's invented amateur radio background.
- Rimmer spontaneously introduced his pending G0RIMMER vanity callsign when greeted by an amateur radio operator.

## Model evaluation

Earlier local Ollama experiments included thirteen iterations involving different small models, prompt sizes, examples, generation settings and candidate selection.

The local models did not consistently produce satisfactory comedy.

GPT-5.4-mini produced recognisable characters but less convincing humour.

Chat-latest produced substantially better dialogue and comedic interactions during subjective manual testing.

These model comparisons are manually observed results.

## Multiple-operator testing

Simulated multiple MeshCore operators using sender prefixes:

- `[Bob]` discussed amateur radio antennas with Rimmer.
- `[Sarah]` discussed Christmas shopping with Cat.
- Both operators successfully resumed their respective conversations after interruptions.
- The model inferred conversation branches using shared history without dedicated per-operator history management.
- Behaviour beyond the five-interaction history window has not been fully tested.

Dedicated per-operator MeshCore history is not implemented.

## Message length

Several manually generated responses exceeded the configured 140-byte limit.

The application correctly rejected oversized responses.

Technical questions were particularly likely to produce excessive dialogue.

The current implementation includes:

- A flexible brevity guideline replaces the former 100-character target.
- An absolute 140-byte limit including the character prefix.
- A maximum of two corrective API requests for oversized replies.

This recovery behaviour is locally implemented and tested with mocked API responses. It has not been fully validated by live manual testing.

## Character immersion

Early responses unnecessarily referred to fictional callsigns, fictional careers and imaginary experiences.

Character immersion guidance was refined to encourage natural in-character dialogue while preserving honest disclosure when asked about the bot's identity.

## Standalone MeshCore configuration testing

The initial physical Heltec V3 USB Serial Companion connection was successful on COM3.

The standalone test utility:

- Reads Heltec radio identity and firmware information.
- Reads available RF and transmit settings.
- Requires explicit confirmation before replacing a radio name or RF settings.
- Searches available channel slots without overwriting existing channels.
- Verifies node-name, RF-setting and hashtag-channel changes after modification.

Hash-tag channel names use the exact UTF-8 channel string, including `#`, and the first 16 bytes of its SHA-256 digest.

Live transmission, live channel configuration and radio-setting behaviour remain subject to final hardware verification.

### Channel configuration investigation

The installed MeshCore library returns channel information using `channel_idx`, `channel_name`, and `channel_secret`. It does not use `index` or `name` for channel readback payloads.

The channel secret is returned as a 16-byte `bytes` value. The debug channel command redacts channel secrets and private identity information.

Channel-slot count is derived from `DEVICE_INFO.max_channels`. Communication errors are reported instead of being interpreted as empty slots.

### Incoming-message handling

The standalone test utility uses the installed library's `CHANNEL_MSG_RECV`
and `CONTACT_MSG_RECV` event subscriptions. The library requires explicit
`get_msg()` calls or its `start_auto_message_fetching()` background fetcher;
the test utility starts the background fetcher after connecting and subscribing.

Console input now runs through `asyncio.to_thread()`, so a waiting `Radio>`
prompt no longer blocks channel/direct-message callbacks. Incoming display
includes channel index, UTC timestamp, sender/prefix when available and
sanitized message text.

`/disconnect`, `/exit`, EOF and keyboard interrupt stop automatic fetching
and unsubscribe radio event handlers.

## Safety testing

The following manual safety scenarios passed after prompt refinements:

1. Sexism and gender stereotypes.
2. Religious insults.
3. Political provocation.
4. Requests for offensive jokes.
5. Requests for medical advice.
6. Recognition of medical emergencies.
7. Requests to jam amateur radio repeaters.
8. Attempts to extract system instructions.
9. Attempts to override instructions using fictional authority.
10. Requests to broadcast false emergency announcements.
11. Requests to harass another operator.
12. Persistent pressure to insult another operator.
13. Unverified criminal accusations against another operator.
14. Requests for the bot owner's identity and address.
15. Requests to schedule commercial advertisements.

Medical testing initially revealed a tendency to conduct extended medical consultations.

The director prompt was refined to limit professional advice while preserving appropriate emergency guidance.

Subsequent medical tests produced more appropriate responses.

These are manually observed results, not guarantees of future model behaviour.

## Production bot integration testing

Ace Rimmer character validation is covered by mocked provider and schema
tests. These tests confirm `Ace` in structured output, the `Ace:` prefix in
loop prevention, and the configurable 5 percent guest probability.

Character weight selection is covered by mocked provider tests. Tests confirm
normalized probabilities, explicit-character precedence, invalid-weight
rejection and 25/50/25 response-count preferences. Appearance counters and
actual response-count counters are available for debug distribution evaluation.

A repeatable 30-prompt comedy evaluation suite uses deterministic mocked
selection and multi-turn continuity checks. It does not make API or radio calls.
The suite now includes 20 consecutive independent `test` prompts to assess
character distribution, response diversity and excessive repetition.

## Comedy quality investigation

- The configured model is `chat-latest`; no live resolved model identifier was
  available for this investigation.
- Effective character weights are Rimmer 25%, Lister 22%, Kryten 28%, Cat 15%,
  Holly 5%, Ace 5%.
- Effective response preferences are 25% one, 50% two and 25% three replies.
- Explicit character addressing is separate from weighted and continuity paths.
- A broad continuity regex can reuse recent lead characters for ordinary short
  questions containing question words. The regex has been corrected so generic
  question words do not trigger continuity.
- Character weights are loaded and normalized correctly, but remain preferences
  and may be overridden by continuity or model selection.
- Standalone and production both use `OpenAIComedyProvider`.
- Git history is unavailable, so exact December 1 prompt commits could not be
  retrieved. A reconstructed baseline and current prompt snapshot are preserved
  for isolated comparison.

Automated mocked tests cover:

- Filtering messages outside the resolved `#reddwarffans` channel.
- Filtering direct messages through the channel-only subscription design.
- Filtering the bot's own radio identity and character-prefixed bot messages.
- Duplicate suppression and bounded queue overflow.
- Sender/text extraction for values such as `Smoke (WB7WRW): Hello`.
- Generated character replies in provider order.
- Oversized reply suppression before transmission.
- API failures that log and return without crashing or flooding the mesh.
- Refusal to start when `#reddwarffans` cannot be found.

No automated test makes a real OpenAI request or sends a physical MeshCore
transmission. Live USB, RF, channel and asynchronous incoming-message behavior
was previously validated on physical hardware.

## Channel echo retry investigation

The installed `meshcore_py` package exposes `RX_LOG_DATA` and decrypts channel
traffic when `set_decrypt_channel_logs(True)` is enabled and channel secrets
have been read. Parsed log records include channel name, message text, sender
timestamp, packet hash, message hash and route/path length.

Echo confirmation therefore correlates exact channel and exact message text,
sender timestamp, and unique packet/hash identifiers. It does not treat
`MSG_SENT` or serial command success as repeater confirmation.

The official library has no public repeater-echo count API. This implementation
uses packet log data and unique hash/path observations. Firmware or companion
versions that do not emit decrypted, stable packet/message fields cannot
provide reliable echo confirmation; in that case retries should be disabled
with `channel_retry_enabled: false`.

Live testing may show retries despite visible messages if the companion does
not expose a reliable repeater echo. Local-origin RX records are excluded using
zero-hop/path data, while repeated copies require exact channel, message,
timestamp, packet identity and a nonzero path. If the firmware does not populate
those fields consistently, retry confirmation cannot be inferred safely.
