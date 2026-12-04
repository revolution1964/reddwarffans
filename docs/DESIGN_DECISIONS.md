# Design Decisions

## Architectural decisions

- Use OpenAI as the primary comedy engine because humour quality is more important than minimising inference costs.
- Keep the model configurable.
- Eventually provide a local SQLite comedy library for internet outages.
- Generate coordinated character exchanges in a single initial API request.
- Use six distinct character profiles and a shared comedy director.
- Use configurable normalized character weights for lead selection in undirected conversations.
- Explicit character names override weighted selection.
- Track character appearance counters for debug distribution analysis.
- Ace Rimmer is an occasional surprise guest with a configurable 5 percent undirected appearance target.
- Explicitly addressing Ace or Ace Rimmer gives Ace priority over regular Rimmer.
- Distinguish Ace Rimmer from regular Rimmer; Ace is heroic and competent, while regular Rimmer remains insecure and pompous.
- Prefer configurable 25/50/25 response-count weights as guidance rather than mandatory reply counts.
- Treat these percentages as flexible guidance rather than strict quotas.
- Maintain five complete recent interactions for conversation continuity.
- Use local in-memory history and `store=False`.
- Enforce ASCII and the configured 140-byte message limit.
- Never blindly truncate punchlines.
- Identify RedDwarfFans as an unofficial entertainment bot.
- Preserve character immersion without misleading users about the bot's identity.
- Direct potentially offensive humour towards fictional characters rather than real people.
- Avoid extended professional medical, legal or financial consultations.
- Suspend comedy during genuine emergencies.
- Begin MeshCore integration with one Heltec V3 and one shared RedDwarfFans identity.
- Prefix messages with the speaking character's name.
- Experiment with dynamic radio display names only after basic integration works.
- Develop on Windows and eventually deploy to Raspberry Pi.
- Keep the application simple, modular and maintainable.

## Completed features

- Character profiles and the comedy director prompt.
- Interactive OpenAI provider using structured JSON output.
- Local in-memory conversation history for the terminal engine.
- Configurable model and five-interaction history limit.
- ASCII normalization and 140-byte reply validation.
- Bounded corrective requests for oversized responses.
- Debug timing and token usage.
- `/clear` and `/history` interactive commands.
- Standalone MeshCore serial test utility for explicit manual node-name, channel, and RF-setting operations.
- Channel readback uses `channel_idx` and `channel_name`; channel secrets remain bytes and are redacted from diagnostics.
- Channel limits come from `DEVICE_INFO.max_channels`, with communication errors treated as errors rather than empty slots.
- The production entry point resolves `#reddwarffans` from channel readback and refuses startup if it is absent.
- Production processing uses a bounded asyncio queue and executes synchronous OpenAI requests through `asyncio.to_thread()`.
- Channel callbacks only enqueue work; generated comedy and transmissions run in a separate worker.
- Incoming identity text is preserved as `Sender: message` context for the existing comedy provider.
- Incoming deduplication is bounded in memory; direct messages and unrelated channels are ignored.
- Automatic transmission remains disabled unless `radio.transmission_enabled` is explicitly true.
- API requests are configurable by requests-per-minute; character transmissions use a random 3-5 second delay between, with configurable bounds.
- Channel transmission retries use MeshCore `RX_LOG_DATA` for exact
  channel/message/timestamp correlation and count unique packet hashes.
- Each character reply is sent sequentially and the next reply waits until the
  current reply receives an echo or exhausts retries.
- Transmissions are sent once without uncertain-result retries.

These statements describe implemented terminal-engine features. They do not imply completed MeshCore integration.

## Unresolved issues

- Live API testing of the oversized-response correction flow.
- Long-term subjective quality evaluation of `chat-latest`.
- Behaviour beyond the terminal engine's five-interaction history window.

## Future requirements

- Per-operator conversation history identified by a stable sender identifier.
- Independent history for each MeshCore operator.
- A bounded channel-conversation history involving RedDwarfFans.
- Fifteen-minute inactivity expiration for per-operator history.
- Configurable history limits and expiration times.
- Duplicate, delayed, missing and out-of-order message handling.
- Conversation-branch isolation between operators.
- Priority for individual operator history when interpreting follow-up questions.
- No mixing of private direct-message history into public channel context.
- Rate limiting and bot-loop prevention.
- Configurable API spending controls.
- Privacy controls and log protection.
- An emergency shutdown mechanism.
- SQLite offline fallback for internet outages.
- Local provider support.
- MeshCore radio communication and Heltec V3 integration.
- Raspberry Pi deployment and automatic recovery.

No permanent MeshCore history or SQLite fallback is currently implemented.
