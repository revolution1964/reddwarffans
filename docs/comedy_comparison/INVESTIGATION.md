# Comedy Quality Investigation

## Configuration findings

- Configured OpenAI model: `chat-latest`.
- No live API identifier was observed, so the alias's resolved model is unknown.
- `OPENAI_MODEL` is present in `.env.example` but the provider currently reads
  the model only from `config.yaml`; it does not apply `OPENAI_MODEL` as an
  environment override.
- Effective character weights are normalized as:
  Rimmer 25%, Lister 22%, Kryten 28%, Cat 15%, Holly 5%, Ace 5%.
- Response-count preferences are normalized as:
  25% one reply, 50% two replies, 25% three replies.
- The live radio delay and radio settings are unrelated to prompt/comedy quality.

## Selection findings

- Explicit character names take precedence.
- The continuity branch now uses only genuine follow-up markers such as
  “tell me more,” “go on,” “what about that,” or references to previous dialogue.
- Generic question words such as `what`, `how`, `why`, `is`, or `it` do not
  trigger continuity by themselves.
- Weighted selection is loaded correctly and reaches the selection directive.
- The model is also explicitly permitted to override weighted lead selection
  for undirected messages, so Python weight data is a preference rather than a
  hard character restriction.
- Character weights do not directly assign supporting characters or guarantee
  an exact distribution.
- The response-count weight is also a preference. The model is no longer given
  an exact mandatory reply count.

## Application findings

- [test_comedy.py](../../test_comedy.py) and [run_bot.py](../../run_bot.py)
  both instantiate `OpenAIComedyProvider` and call `generate()`.
- The standalone and radio bot therefore share the same provider, prompt,
  history, validation and correction logic.
- No Git repository or Git history is available, so exact December 1 commits
  cannot be inspected.
- The December 1 standalone success is documented in `TEST_RESULTS.md`.
- The available December 1 baseline has been reconstructed as
  `prompts/director_original_dec1.txt`.
- The current prompt was preserved as `current_director.txt` before further
  comedy behavior changes.

## Prompt comparison findings

The reconstructed standalone prompt is conversation-oriented and brief but less
directive about:

- Explicit miniature-sitcom scene construction.
- Character setups, disagreements and callbacks.
- Characters speaking to each other.
- Specific imaginative fictional anecdotes.
- Repeating a character in a three-message exchange.

The current implementation adds weighted and response-count directives,
timezone context, Ace Rimmer, and more structured scene guidance. It also
removed the fixed 50/40/10 count target and replaced the 100-character target
with flexible brevity. These changes affect model behavior and may contribute to
isolated one-line exchanges.

No further prompt or selection change has been made in this investigation.

## A/B tool

- Mocked report: [../../comedy_ab_report.json](../../comedy_ab_report.json)
- Current snapshot: [current_director.txt](current_director.txt)
- Original reconstruction: [../../prompts/director_original_dec1.txt](../../prompts/director_original_dec1.txt)
- Live model calls require `python comedy_comparison.py --live --confirm-live`.
- Automated/mock runs make no OpenAI or radio calls.
