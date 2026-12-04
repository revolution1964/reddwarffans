from __future__ import annotations

import sys
from pathlib import Path

import yaml

from providers.openai_provider import ComedyProviderError, OpenAIComedyProvider


PROJECT_ROOT = Path(__file__).resolve().parent


def load_debug_default() -> bool:
    config_path = PROJECT_ROOT / "config.yaml"
    with config_path.open("r", encoding="utf-8") as config_file:
        config = yaml.safe_load(config_file) or {}
    debug_config = config.get("debug", {})
    return bool(debug_config.get("enabled", False))


def print_banner() -> None:
    print("=" * 52)
    print("RedDwarfFans Interactive Comedy Engine")
    print("Unofficial fictional entertainment bot")
    print("=" * 52)
    print("Type /help for commands or /exit to leave.")


def print_help() -> None:
    print("Commands:")
    print("  /exit   - Exit the program")
    print("  /debug  - Toggle performance and token statistics")
    print("  /clear  - Clear conversation history")
    print("  /history - Display conversation history")
    print("  /help   - Display available commands")


def print_history(provider: OpenAIComedyProvider) -> None:
    history = provider.get_history()
    if not history:
        print("Conversation history is empty.")
        return
    for index, interaction in enumerate(history, start=1):
        print(f"{index}. You: {interaction['user_message']}")
        for reply in interaction["replies"]:
            print(f'{reply["character"]}: {reply["message"]}')


def main() -> int:
    print_banner()

    provider: OpenAIComedyProvider
    try:
        provider = OpenAIComedyProvider(PROJECT_ROOT)
    except ComedyProviderError as error:
        print(f"Startup error: {error}")
        print("No API request has been made.")
        return 1

    debug = load_debug_default()

    while True:
        try:
            user_message = input("\nYou: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nGoodbye.")
            return 0

        if not user_message:
            continue
        if user_message == "/exit":
            print("Goodbye.")
            return 0
        if user_message == "/debug":
            debug = not debug
            print(f"Debug mode: {'on' if debug else 'off'}")
            continue
        if user_message == "/clear":
            provider.clear_history()
            print("Conversation history cleared.")
            continue
        if user_message == "/history":
            print_history(provider)
            continue
        if user_message == "/help":
            print_help()
            continue

        try:
            result = provider.generate(user_message)
        except ComedyProviderError as error:
            print(f"Error: {error}")
            continue

        for reply in result["replies"]:
            print(f'{reply["character"]}: {reply["message"]}')

        if debug:
            elapsed = result["elapsed_seconds"]
            usage = result["usage"]
            print(
                f"[debug] elapsed={elapsed:.3f}s "
                f"input_tokens={usage['input_tokens']} "
                f"output_tokens={usage['output_tokens']} "
                f"total_tokens={usage['total_tokens']}"
            )

    return 0


if __name__ == "__main__":
    sys.exit(main())
