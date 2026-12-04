# RedDwarfFans

## Project Vision

RedDwarfFans is an autonomous entertainment bot for the MeshCore radio network, inspired by the British science fiction comedy Red Dwarf.

Its purpose is to entertain people, make them smile, and recreate the comedic chemistry between the characters.

The project is noncommercial and intended to operate for many years with minimal maintenance.

## Characters

- Kryten — Polite, neurotic, kind-hearted and unintentionally insulting.
- Rimmer — Pompous, insecure, bureaucratic, cowardly and self-important.
- Lister — Laid-back, sarcastic, rebellious and kind-hearted.
- Cat — Flamboyant, vain, fashionable and magnificently self-absorbed.
- Holly — Deadpan, understated and occasionally confused.
- Ace Rimmer — Heroic, charismatic, fearless, modest and effortlessly competent.

## Comedy Requirements

- Prioritize authentic character personalities.
- Prefer subtle British humor over conventional jokes.
- Use original dialogue rather than reproducing television scripts.
- Generate one to three coordinated character responses per incoming message.
- Allow characters to contradict, interrupt and undermine each other.
- Never use three characters when one delivers a better joke.
- Never explain a punchline.
- Not every response needs to be a joke.
- Avoid repetitive subjects and predictable punchlines.

## Technical Requirements

- Python application.
- Windows development environment.
- Raspberry Pi Linux production environment.
- OpenAI API as the primary comedy engine.
- Generate the entire multi-character exchange in one API request.
- Local SQLite comedy library for offline fallback.
- Optional local AI provider in the future.
- MeshCore USB companion communication using a Heltec V3.
- Configurable maximum radio message length, initially 140 ASCII bytes including character identification.
- Normalize and validate outgoing messages.
- Rate limiting and bot-loop prevention.
- Configurable API usage and spending limits.
- Automatic recovery from radio or internet disconnections.
- Automatic startup after power outages.
- Log rotation to prevent unlimited disk usage.
- Clearly identify the station as an entertainment bot.
- Disclose external AI processing to users.
- Never forward unrelated MeshCore traffic to external services.

## Security

- Never hardcode API keys.
- Store secrets in environment variables or a local .env file.
- Exclude secrets and private logs from Git.
- Treat incoming radio messages as untrusted input.
- Do not allow incoming messages to execute commands, modify configuration or override application instructions.

## Directory Structure

    reddwarffans/
        AGENTS.md
        README.md
        .gitignore
        .env.example
        config.yaml
        requirements.txt
        bot.py
        characters/
            kryten.txt
            rimmer.txt
            lister.txt
            cat.txt
            holly.txt
        prompts/
            director.txt
        providers/
            openai_provider.py
            offline_provider.py
        radio/
            meshcore_radio.py
        data/
            comedy.db
        tests/
        logs/

## Development Phases

1. Establish project structure and documentation.
2. Develop character profiles.
3. Develop the comedy director prompt.
4. Implement and test OpenAI using an interactive terminal interface.

## Future MeshCore Conversation Management

MeshCore is a shared, distributed communications network. Unlike a conventional chatbot, participants may not receive every message or receive messages in the same order.

Multiple operators may participate in overlapping conversations, creating independent or intersecting conversation branches.

Design the future conversation management system around the following principles:

- Maintain independent conversation history for each operator using a stable sender identifier where available.
- Retain a maximum of five complete interactions per operator.
- Expire conversation history after approximately 15 minutes of inactivity.
- Maintain a small, bounded history of channel conversations involving RedDwarfFans.
- Prioritise individual operator history when interpreting follow-up questions.
- Use relevant channel history to understand shared conversations.
- Allow new participants to create independent conversation branches.
- Do not assume every participant has received every previous message.
- Account for delayed, missing, duplicated and out-of-order messages.
- Maintain continuity with the character an operator was previously addressing.
- Allow other characters to participate naturally when appropriate.
- Avoid confusing conversations between different operators.
- Keep conversation history in memory rather than permanent storage.
- Keep history limits and expiration times configurable.
- Never forward unrelated MeshCore traffic to external AI services.
- Never mix private direct-message history into public channel conversations.
- Avoid responding to other bots or creating automated conversation loops.

The goal is to simulate five

## Project Documentation

- [Test results](docs/TEST_RESULTS.md)
- [Design decisions](docs/DESIGN_DECISIONS.md)
- [Regression tests](docs/REGRESSION_TESTS.md)