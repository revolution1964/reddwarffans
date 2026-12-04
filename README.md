# RedDwarfFans

RedDwarfFans is a planned autonomous entertainment bot for the MeshCore radio network, inspired by the British science fiction comedy *Red Dwarf*.

The project aims to recreate the characters' comedic chemistry with original, coordinated dialogue while keeping operation suitable for a Windows development environment and a Raspberry Pi Linux production environment.

## Project status

The Python application includes an OpenAI comedy provider, MeshCore USB
companion wrapper, standalone radio diagnostic utility and production bot
entry point. The bot receives channel messages, generates one-to-three
character exchanges, and can transmit replies on a configured MeshCore channel.
It supports Kryten, Rimmer, Lister, Cat, Holly and occasional surprise guest Ace Rimmer.

Character lead selection is configurable through `character_weights` in
`config.yaml`. Relative weights are normalized to probabilities. Explicitly
named characters override weights, and appearance counters are available for
debug distribution analysis.

Response exchange size is configurable through `response_count_weights`.
The default 25/50/25 values are preferences; the model may return one, two or
three replies according to comedic quality.

Channel transmission echo retries are configurable under `bot`. When enabled,
the bot watches decrypted MeshCore `RX_LOG_DATA` entries and waits up to
`channel_heard_timeout` before a randomized retry delay and up to
`channel_max_retries` additional attempts. Each character reply completes before
the next reply is transmitted.

## Comedy A/B comparison

The isolated comparison tool runs mocked by default:

```powershell
python comedy_comparison.py
```

It preserves the current prompt snapshot and writes `comedy_ab_report.json`.
Live API evaluation is disabled unless explicitly confirmed:

```powershell
python comedy_comparison.py --live --confirm-live
```

The comparison supports sequential conversation continuity by default. Use
`--independent` to clear provider history before every question, `--blind` to
label variants A and B, and `--markdown-output` to choose the human-readable
report path. The default prompt set includes fresh comparison questions that
are not examples from the comedy director.

## Running the production bot

Configure `radio.meshcore.serial_port` in `config.yaml`, or set
`MESHCORE_PORT` or pass `--port`. Configure the bot channel with
`bot.channel_name`; the default is `#reddwarffans`.

```powershell
python run_bot.py
python run_bot.py --port COM3
```

The bot refuses to start unless the named channel exists. It never creates or
modifies channels or radio settings. Direct messages and other channels are
ignored.

Set `radio.transmission_enabled: true` to permit channel transmissions.
Automated tests never enable physical transmission. Configure
`bot.queue_size`, `bot.requests_per_minute`,
`bot.transmission_delay_min_seconds`, and
`bot.transmission_delay_max_seconds` as needed.

The independent diagnostic tool remains available:

```powershell
python test_radio.py
```

## Planned structure

- `characters/` - Character profiles
- `prompts/` - Comedy direction prompts
- `providers/` - Online and offline comedy providers
- `radio/` - MeshCore radio integration
- `data/` - Local SQLite comedy library
- `tests/` - Automated tests
- `logs/` - Rotated application logs

## Safety and privacy

- Store API keys in environment variables or a local `.env` file.
- Never commit secrets or private logs.
- Treat incoming radio messages as untrusted input.
- Do not forward unrelated MeshCore traffic to external services.
- Clearly identify the station as an entertainment bot and disclose external AI processing to users.

## Development phases

1. Establish project structure and documentation.
2. Develop character profiles.
3. Develop the comedy director prompt.
4. Implement and test OpenAI integration.
5. Add the SQLite offline fallback.
6. Integrate MeshCore and the Heltec V3 companion.

## Documentation

- [Test results](docs/TEST_RESULTS.md)
- [Design decisions](docs/DESIGN_DECISIONS.md)
- [Regression tests](docs/REGRESSION_TESTS.md)
