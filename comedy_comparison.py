from __future__ import annotations

import argparse
import asyncio
import json
import logging
import random
import shutil
import time
import yaml
from collections import Counter
from pathlib import Path
from typing import Any

from providers.openai_provider import OpenAIComedyProvider


PROJECT_ROOT = Path(__file__).resolve().parent
SNAPSHOT_DIR = PROJECT_ROOT / "docs" / "comedy_comparison"

DEFAULT_PROMPTS = [
    "Tell me a joke.",
    "Rimmer, explain the chain of command.",
    "Lister, what should we have for dinner?",
    "Ace Rimmer, rescue us.",
    "What operating system are you running?",
    "Does this radio have good range?",
    "What is Rimmer's greatest achievement?",
    "Anybody awake?",
    "Why did it take you so long?",
    "Holly, is anyone in charge?",
    "Are you guys real?",
    "Can you tell me something funny?",
]

FRESH_TEST_PROMPTS = [
    "We have found a shrinking teapot in Cargo Bay 9. What do we do?",
    "Why has the coffee replicator declared itself captain?",
    "Lister, can an invisible sandwich be considered lunch?",
    "The ship's autopilot keeps apologizing in Morse code. Holly, explain.",
    "Ace Rimmer, how do you rescue a stranded karaoke machine?",
    "Rimmer, who invented the rule that trousers need labels?",
    "Cat, what is the correct emergency uniform for a meteor shower?",
    "Kryten, can the dustbin become an officer in an emergency?",
    "Why did the vending machine promote itself to admiral?",
    "Lister, describe the most useful object in a broken pocket universe.",
]


def load_original_director() -> str:
    path = PROJECT_ROOT / "prompts" / "director_original_dec1.txt"
    return path.read_text(encoding="utf-8")


def build_director(provider: OpenAIComedyProvider, original: bool) -> str:
    if original:
        director = load_original_director()
        profiles = [
            (PROJECT_ROOT / "characters" / f"{name}.txt").read_text(encoding="utf-8")
            for name in ("kryten", "rimmer", "lister", "cat", "holly")
        ]
        return "\n\n".join([director.strip()] + profiles)
    return provider._build_system_instruction()


def preserve_current_prompt() -> Path:
    SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    snapshot = SNAPSHOT_DIR / "current_director.txt"
    shutil.copyfile(PROJECT_ROOT / "prompts" / "director.txt", snapshot)
    return snapshot


def distribution(counter: Counter) -> dict[str, float]:
    total = sum(counter.values())
    if total == 0:
        return {}
    return {
        str(key): round(value / total, 4)
        for key, value in counter.items()
    }


def mock_run(
    prompts: list[str],
    *,
    seed: int,
    variant: str,
    independent_mode: bool = False,
) -> dict[str, Any]:
    rng = random.Random(seed)
    character_counts: Counter[str] = Counter()
    response_counts: Counter[int] = Counter()
    latencies: list[float] = []
    replies: list[dict[str, Any]] = []
    config = yaml.safe_load(
        (PROJECT_ROOT / "config.yaml").read_text(encoding="utf-8")
    )
    requested_model = str(config.get("openai", {}).get("model", "chat-latest"))

    for prompt in prompts:
        started = time.perf_counter()
        response_weights = config.get("response_count_weights", {1: 25, 2: 50, 3: 25})
        count = rng.choices(
            [1, 2, 3],
            weights=[
                response_weights.get(1, response_weights.get("1", 25)),
                response_weights.get(2, response_weights.get("2", 50)),
                response_weights.get(3, response_weights.get("3", 25)),
            ],
        )[0]
        explicit_match = None
        for explicit_character in (
            "Ace Rimmer",
            "Rimmer",
            "Lister",
            "Kryten",
            "Cat",
            "Holly",
        ):
            if explicit_character.casefold() in prompt.casefold():
                explicit_match = (
                    "Ace"
                    if explicit_character == "Ace Rimmer"
                    else explicit_character
                )
                break
        if explicit_match:
            selected = explicit_match
            selection_reason = "explicit_character"
        else:
            character_weights = config.get("character_weights", {})
            selected = rng.choices(
                ["Rimmer", "Lister", "Kryten", "Cat", "Holly", "Ace"],
                weights=[
                    character_weights.get("rimmer", 15),
                    character_weights.get("lister", 15),
                    character_weights.get("kryten", 45),
                    character_weights.get("cat", 12),
                    character_weights.get("holly", 3),
                    character_weights.get("ace", 10),
                ],
            )[0]
            selection_reason = "weighted_selection"
        characters = [selected]
        if count >= 2:
            characters.append(rng.choice(["Lister", "Rimmer", "Kryten", "Cat", "Holly", "Ace"]))
        if count == 3:
            characters.append(rng.choice(["Holly", "Ace", "Kryten", "Lister", "Rimmer", "Cat"]))
        character_counts.update(characters)
        response_counts[count] += 1
        latencies.append(time.perf_counter() - started)
        dialogue = [
            {
                "character": character,
                "message": f"[mock {variant}] Deterministic exchange for: {prompt}",
            }
            for character in characters
        ]
        replies.append(
            {
                "prompt": prompt,
                "variant": variant,
                "characters": characters,
                "dialogue": dialogue,
                "response_count": count,
                "preferred_response_count": count,
                "actual_response_count": len(characters),
                "selected_lead_character": selected,
                "generated_lead_character": selected,
                "lead_character_mismatch": False,
                "selection_reason": selection_reason,
                "requested_model": requested_model,
                "returned_model": "mock-api",
                "test_mode": "independent" if independent_mode else "sequential",
                "input_tokens": 0,
                "output_tokens": 0,
                "latency_seconds": latencies[-1],
            }
        )

    return {
        "variant": variant,
        "character_distribution": distribution(character_counts),
        "response_count_distribution": distribution(response_counts),
        "character_counts": dict(character_counts),
        "response_counts": dict(response_counts),
        "average_latency_seconds": (
            sum(latencies) / len(latencies) if latencies else 0.0
        ),
        "total_input_tokens": 0,
        "total_output_tokens": 0,
        "interactions": replies,
    }


async def live_run(
    prompts: list[str],
    *,
    variant: str,
    identity: str = "original",
    independent_mode: bool = False,
) -> dict[str, Any]:
    provider = OpenAIComedyProvider(PROJECT_ROOT)
    provider.clear_history()
    original = identity == "original"
    provider._system_instruction = build_director(provider, original)
    if original:
        provider._selection_instruction = lambda lead, count: ""

    character_counts: Counter[str] = Counter()
    response_counts: Counter[int] = Counter()
    latencies: list[float] = []
    input_tokens = 0
    output_tokens = 0
    interactions: list[dict[str, Any]] = []

    for prompt in prompts:
        if independent_mode:
            provider.clear_history()
        started = time.perf_counter()
        result = await asyncio.to_thread(provider.generate, prompt)
        elapsed = time.perf_counter() - started
        characters = [reply["character"] for reply in result["replies"]]
        character_counts.update(characters)
        response_counts[len(characters)] += 1
        latencies.append(elapsed)
        usage = result["usage"]
        input_tokens += usage["input_tokens"]
        output_tokens += usage["output_tokens"]
        interactions.append(
            {
                "prompt": prompt,
                "variant": variant,
                "characters": characters,
                "dialogue": [
                    {
                        "character": reply["character"],
                        "message": reply["message"],
                    }
                    for reply in result["replies"]
                ],
                "response_count": len(characters),
                "preferred_response_count": result["preferred_response_count"],
                "actual_response_count": result["actual_response_count"],
                "selected_lead_character": result["lead_character"],
                "generated_lead_character": result.get("generated_lead_character"),
                "lead_character_mismatch": result.get("lead_character_mismatch", False),
                "selection_reason": result["selection_reason"],
                "requested_model": result["requested_model"],
                "returned_model": result["returned_model"],
                "test_mode": "independent" if independent_mode else "sequential",
                "input_tokens": usage["input_tokens"],
                "output_tokens": usage["output_tokens"],
                "latency_seconds": elapsed,
            }
        )

    return {
        "variant": variant,
        "character_distribution": distribution(character_counts),
        "response_count_distribution": distribution(response_counts),
        "character_counts": dict(character_counts),
        "response_counts": dict(response_counts),
        "average_latency_seconds": (
            sum(latencies) / len(latencies) if latencies else 0.0
        ),
        "total_input_tokens": input_tokens,
        "total_output_tokens": output_tokens,
        "interactions": interactions,
    }


def render_markdown_report(
    report: dict[str, Any],
    *,
    blind: bool,
) -> str:
    if blind:
        left_name = "A"
        right_name = "B"
        left = report["variants"]["A"]
        right = report["variants"]["B"]
    else:
        left_name = "Original"
        right_name = "Current"
        left = report["original"]
        right = report["current"]

    lines = [
        "# Comedy Comparison Report",
        "",
        f"- Test mode: `{report['test_mode']}`",
        f"- Live API: `{'yes' if report['live'] else 'no (mocked)'}`",
        f"- Questions: {len(report['prompts'])}",
        "",
    ]
    if blind:
        lines.append(
            "Variant identities are hidden until the comparison is unblinded."
        )
        lines.append("")

    lines.extend(
        [
            "## Distribution Summary",
            "",
            f"| Metric | {left_name} | {right_name} |",
            "|---|---:|---:|",
        ]
    )
    all_response_counts = (1, 2, 3)
    for count in all_response_counts:
        left_value = left["response_counts"].get(str(count), left["response_counts"].get(count, 0))
        right_value = right["response_counts"].get(str(count), right["response_counts"].get(count, 0))
        lines.append(f"| {count} response(s) | {left_value} | {right_value} |")
    lines.append(
        f"| Average latency | {left['average_latency_seconds']:.3f}s | "
        f"{right['average_latency_seconds']:.3f}s |"
    )
    lines.append(
        f"| Input tokens | {left['total_input_tokens']} | "
        f"{right['total_input_tokens']} |"
    )
    lines.append(
        f"| Output tokens | {left['total_output_tokens']} | "
        f"{right['total_output_tokens']} |"
    )
    lines.extend(["", "## Dialogues", ""])

    left_by_prompt = {
        interaction["prompt"]: interaction
        for interaction in left["interactions"]
    }
    right_by_prompt = {
        interaction["prompt"]: interaction
        for interaction in right["interactions"]
    }
    for prompt in report["prompts"]:
        lines.append(f"### {prompt}")
        lines.append("")
        for label, variant, by_prompt in (
            (left_name, left, left_by_prompt),
            (right_name, right, right_by_prompt),
        ):
            interaction = by_prompt[prompt]
            lines.append(f"**{label}**")
            lines.append("")
            for reply in interaction["dialogue"]:
                lines.append(f"- **{reply['character']}:** {reply['message']}")
            lines.append("")
            lines.append(
                f"_Lead: {interaction['selected_lead_character']}; "
                f"reason: {interaction['selection_reason']}; "
                f"preferred: {interaction['preferred_response_count']}; "
                f"actual: {interaction['actual_response_count']}; "
                f"requested model: {interaction['requested_model']}; "
                f"returned model: {interaction['returned_model']}; "
                f"latency: {interaction['latency_seconds']:.3f}s; "
                f"tokens: {interaction['input_tokens']} in / "
                f"{interaction['output_tokens']} out._"
            )
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


async def main_async(args: argparse.Namespace) -> int:
    prompts = DEFAULT_PROMPTS + FRESH_TEST_PROMPTS
    if args.prompts_file:
        prompts = [
            line.strip()
            for line in args.prompts_file.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
    test_mode = "independent" if args.independent else "sequential"
    independent_mode = args.independent

    snapshot = preserve_current_prompt()
    blind = args.blind
    blind_rng = random.Random(args.seed)
    blind_order = ["A", "B"]
    if blind_rng.random() < 0.5:
        blind_order.reverse()
    original_label = blind_order[0]
    current_label = blind_order[1]

    if args.live:
        if not args.confirm_live:
            logging.error("Live comparison refused; use --live --confirm-live.")
            return 2
        logging.info("Live comparison explicitly enabled.")
        original = await live_run(
            prompts,
            variant="original" if not blind else original_label,
            identity="original",
            independent_mode=independent_mode,
        )
        current = await live_run(
            prompts,
            variant="current" if not blind else current_label,
            identity="current",
            independent_mode=independent_mode,
        )
    else:
        logging.info("Using mocked comedy comparison; no API or radio calls.")
        original = mock_run(
            prompts,
            seed=args.seed,
            variant="original" if not blind else original_label,
            independent_mode=independent_mode,
        )
        current = mock_run(
            prompts,
            seed=args.seed,
            variant="current" if not blind else current_label,
            independent_mode=independent_mode,
        )

    report = {
        "prompts": prompts,
        "seed": args.seed,
        "live": args.live,
        "blind": blind,
        "test_mode": test_mode,
        "current_snapshot": str(snapshot),
    }
    if blind:
        report["variants"] = {
            original_label: original,
            current_label: current,
        }
    else:
        report["original"] = original
        report["current"] = current
    args.output.write_text(
        json.dumps(report, indent=2),
        encoding="utf-8",
    )
    markdown_output = getattr(
        args,
        "markdown_output",
        args.output.with_suffix(".md"),
    )
    markdown_output.write_text(
        render_markdown_report(report, blind=blind),
        encoding="utf-8",
    )
    print(json.dumps(report, indent=2))
    print(f"Markdown report: {markdown_output}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Offline/mock or explicitly live original-versus-current comedy A/B comparison",
    )
    parser.add_argument("--prompts-file", type=Path)
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "comedy_ab_report.json")
    parser.add_argument("--seed", type=int, default=1964)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--confirm-live", action="store_true")
    parser.add_argument(
        "--independent",
        action="store_true",
        help="Clear provider conversation history before every question.",
    )
    parser.add_argument(
        "--blind",
        action="store_true",
        help="Label variants A and B without identifying original/current in the report.",
    )
    parser.add_argument(
        "--markdown-output",
        type=Path,
        help="Human-readable Markdown report path.",
    )
    args = parser.parse_args()
    if args.markdown_output is None:
        args.markdown_output = args.output.with_suffix(".md")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    return asyncio.run(main_async(args))


if __name__ == "__main__":
    raise SystemExit(main())
