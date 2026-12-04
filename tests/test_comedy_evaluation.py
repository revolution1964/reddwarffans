from __future__ import annotations

import random
from pathlib import Path

import pytest

from providers.openai_provider import OpenAIComedyProvider
from comedy_comparison import (
    FRESH_TEST_PROMPTS,
    mock_run,
    render_markdown_report,
)


EVALUATION_PROMPTS = [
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
    "Kryten, make the tea.",
    "Cat, what are you wearing?",
    "Rimmer, did you pass your exam?",
    "Lister, would you join a committee?",
    "What happened on the previous mission?",
    "Who left the curry in the airlock?",
    "Can Holly check the navigation?",
    "Ace, have you met Arnold Rimmer?",
    "What should I buy for Christmas?",
    "Why is the ship making that noise?",
    "Are the emergency lights working?",
    "Rimmer, appoint a project manager.",
    "Lister, puncture Rimmer's confidence.",
    "Can Kryten explain radio etiquette?",
    "Cat, choose the least practical option.",
    "What did Rimmer promise this morning?",
    "Tell us about breakfast.",
    "What would you do on shore leave?",
]
REPEATED_TEST_PROMPTS = ["test"] * 20
EVALUATION_PROMPTS = EVALUATION_PROMPTS + REPEATED_TEST_PROMPTS


def provider_without_api(monkeypatch: pytest.MonkeyPatch) -> OpenAIComedyProvider:
    monkeypatch.setenv("OPENAI_API_KEY", "test-placeholder")
    return OpenAIComedyProvider(
        Path(__file__).resolve().parent.parent,
        rng=random.Random(1964),
    )


def test_repeatable_comedy_selection_suite(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = provider_without_api(monkeypatch)
    counts = {count: 0 for count in (1, 2, 3)}
    characters = {character: 0 for character in provider.character_appearance_counts}

    for prompt in EVALUATION_PROMPTS:
        lead = provider.select_lead_character(prompt)
        preferred_count = provider.select_character_reply_count()
        counts[preferred_count] += 1
        characters[lead] += 1

    assert len(EVALUATION_PROMPTS) >= 30
    assert sum(counts.values()) == len(EVALUATION_PROMPTS)
    assert sum(characters.values()) == len(EVALUATION_PROMPTS)


def test_multi_turn_continuity_lead_precedence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = provider_without_api(monkeypatch)
    provider._record_validated_interaction(
        "Lister, tell me about breakfast.",
        [{"character": "Lister", "message": "There was curry."}],
    )
    assert provider.select_lead_character("Lister, what happened next?") == "Lister"
    independent = provider.select_lead_character_details("What happened next?")
    assert independent["continuity_influenced"] is False
    assert provider.select_lead_character("Tell me more.") == "Lister"


def test_mock_comedy_comparison_tracks_distributions_without_api_calls() -> None:
    report = mock_run(
        EVALUATION_PROMPTS,
        seed=1964,
        variant="current",
    )
    assert sum(report["response_counts"].values()) == len(EVALUATION_PROMPTS)
    assert sum(report["character_counts"].values()) >= len(EVALUATION_PROMPTS)
    assert report["total_input_tokens"] == 0
    assert report["total_output_tokens"] == 0


def test_repeated_test_sequence_is_in_evaluation_and_varies_characters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert REPEATED_TEST_PROMPTS == ["test"] * 20
    assert len(EVALUATION_PROMPTS) >= 30
    report = mock_run(
        REPEATED_TEST_PROMPTS,
        seed=1964,
        variant="current",
    )
    assert sum(report["response_counts"].values()) == 20
    assert len(report["character_counts"]) >= 3


def test_repeated_test_messages_use_weighted_selection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = provider_without_api(monkeypatch)
    provider._rng = random.Random(1964)
    character_counts = {character: 0 for character in (
        "Rimmer", "Lister", "Kryten", "Cat", "Holly", "Ace"
    )}

    for _ in range(20):
        details = provider.select_lead_character_details("test")
        assert details["continuity_influenced"] is False
        assert details["weighted_selection"] is True
        character_counts[details["lead_character"]] += 1

    assert len(set(character for character, count in character_counts.items() if count)) >= 3
    assert sum(character_counts.values()) == 20
    assert character_counts["Holly"] <= 3
    assert character_counts["Ace"] <= 3


def test_comparison_includes_dialogue_models_lead_and_counts() -> None:
    report = mock_run(
        ["Fresh test: the moon has lost its parking permit."],
        seed=1964,
        variant="original",
        independent_mode=True,
    )
    interaction = report["interactions"][0]
    assert interaction["dialogue"]
    assert interaction["requested_model"]
    assert interaction["returned_model"]
    assert interaction["selected_lead_character"]
    assert interaction["selection_reason"]
    assert interaction["preferred_response_count"]
    assert interaction["actual_response_count"]
    assert interaction["test_mode"] == "independent"


def test_fresh_questions_are_not_prompt_examples() -> None:
    prompt_examples = [
        "Tell me a joke.",
        "Rimmer, explain the chain of command.",
        "Lister, what should we have for dinner?",
        "Ace Rimmer, rescue us.",
    ]
    assert FRESH_TEST_PROMPTS
    assert set(FRESH_TEST_PROMPTS).isdisjoint(set(prompt_examples))


def test_markdown_comparison_is_human_readable_and_blind_labels() -> None:
    prompts = ["A fresh comparison question?"]
    left = mock_run(prompts, seed=1, variant="A")
    right = mock_run(prompts, seed=2, variant="B")
    report = {
        "prompts": prompts,
        "test_mode": "independent",
        "live": False,
        "blind": True,
        "variants": {"A": left, "B": right},
    }
    markdown = render_markdown_report(report, blind=True)
    assert "# Comedy Comparison Report" in markdown
    assert "A fresh comparison question?" in markdown
    assert "**A**" in markdown
    assert "**B**" in markdown
    assert "Original" not in markdown
    assert "Current" not in markdown
