from __future__ import annotations

from pathlib import Path

import json
import logging
import random
import pytest
import yaml
from types import SimpleNamespace
from unittest.mock import Mock

from providers.openai_provider import (
    ComedyProviderError,
    OpenAIComedyProvider,
)


def provider_without_api(monkeypatch: pytest.MonkeyPatch) -> OpenAIComedyProvider:
    monkeypatch.setenv("OPENAI_API_KEY", "test-placeholder")
    root = Path(__file__).resolve().parent.parent
    return OpenAIComedyProvider(root)


def test_ascii_normalization(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = provider_without_api(monkeypatch)
    assert provider.normalize_ascii("The radio\u2019s range\u2014yes.") == (
        "The radio's range-yes."
    )


def test_valid_reply(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = provider_without_api(monkeypatch)
    replies = provider.validate_replies(
        {"replies": [{"character": "Lister", "message": "It is for chatting."}]}
    )
    assert replies == [{"character": "Lister", "message": "It is for chatting."}]


def test_ace_reply_is_valid(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = provider_without_api(monkeypatch)
    replies = provider.validate_replies(
        {"replies": [{"character": "Ace", "message": "Smoke me a kipper."}]}
    )
    assert replies == [{"character": "Ace", "message": "Smoke me a kipper."}]


def test_structured_output_schema_accepts_ace(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = provider_without_api(monkeypatch)
    schema = provider._text_format()["format"]["schema"]
    character_schema = schema["properties"]["replies"]["items"]["properties"]["character"]
    assert "Ace" in character_schema["enum"]


def test_rejects_too_many_replies(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = provider_without_api(monkeypatch)
    payload = {
        "replies": [
            {"character": "Lister", "message": "One."},
            {"character": "Rimmer", "message": "Two."},
            {"character": "Kryten", "message": "Three."},
            {"character": "Cat", "message": "Four."},
        ]
    }
    with pytest.raises(ComedyProviderError):
        provider.validate_replies(payload)


def test_rejects_invalid_character(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = provider_without_api(monkeypatch)
    with pytest.raises(ComedyProviderError):
        provider.validate_replies(
            {"replies": [{"character": "Unknown", "message": "Hello."}]}
        )


def test_rejects_reply_over_byte_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = provider_without_api(monkeypatch)
    provider.max_message_length = 20
    with pytest.raises(ComedyProviderError):
        provider.validate_replies(
            {"replies": [{"character": "Lister", "message": "This is much too long."}]}
        )


def test_initial_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = provider_without_api(monkeypatch)
    assert provider.model == "chat-latest"
    assert provider.max_character_replies == 3
    assert provider.max_message_length == 140
    assert provider.conversation_history_enabled is True
    assert provider.conversation_history_limit == 5

    root = Path(__file__).resolve().parent.parent
    with (root / "config.yaml").open("r", encoding="utf-8") as config_file:
        config = yaml.safe_load(config_file)

    assert config["debug"]["enabled"] is False
    assert isinstance(config["radio"]["transmission_enabled"], bool)
    assert config["offline"]["fallback_implemented"] is False
    assert config["comedy"]["ace_guest_probability"] == 0.05
    assert provider.ace_guest_probability == 0.05
    assert config["character_weights"] == {
        "rimmer": 25,
        "lister": 25,
        "kryten": 25,
        "cat": 12,
        "ace": 10,
        "holly": 3,
    }
    assert config["response_count_weights"] == {1: 25, 2: 50, 3: 25}
    assert config["bot"]["channel_retry_enabled"] is True
    assert config["bot"]["channel_heard_timeout"] == 3.0
    assert config["bot"]["channel_max_retries"] == 2
    assert config["bot"]["channel_retry_delay_min"] == 0.5
    assert config["bot"]["channel_retry_delay_max"] == 2.0


def test_character_weights_are_normalized(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = provider_without_api(monkeypatch)
    assert provider.character_weights["rimmer"] == 0.25
    assert provider.character_weights["lister"] == 0.25
    assert provider.character_weights["kryten"] == 0.25
    assert provider.character_weights["cat"] == 0.12
    assert provider.character_weights["holly"] == 0.03
    assert provider.character_weights["ace"] == 0.10


def test_weighted_lead_selection_uses_configured_weights(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = provider_without_api(monkeypatch)
    provider.character_weights = {
        "rimmer": 0.0,
        "lister": 0.0,
        "kryten": 0.0,
        "cat": 0.0,
        "holly": 0.0,
        "ace": 1.0,
    }
    provider._rng = random.Random(1)
    assert provider.select_lead_character("An undirected question") == "Ace"


def test_explicit_character_address_overrides_weighted_selection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = provider_without_api(monkeypatch)
    provider.character_weights = {
        "rimmer": 1.0,
        "lister": 0.0,
        "kryten": 0.0,
        "cat": 0.0,
        "holly": 0.0,
        "ace": 0.0,
    }
    assert provider.select_lead_character("Ace Rimmer, what happened?") == "Ace"
    assert provider.select_lead_character("Lister, tell me a joke.") == "Lister"
    assert provider.select_lead_character("Rimmer, explain it.") == "Rimmer"


def test_lead_selection_details_identify_explicit_and_weighted_paths(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = provider_without_api(monkeypatch)
    provider.character_weights = {
        "rimmer": 1.0,
        "lister": 0.0,
        "kryten": 0.0,
        "cat": 0.0,
        "holly": 0.0,
        "ace": 0.0,
    }
    explicit = provider.select_lead_character_details("Ace Rimmer, what happened?")
    assert explicit["explicitly_addressed"] is True
    assert explicit["weighted_selection"] is False
    assert explicit["lead_character"] == "Ace"

    weighted = provider.select_lead_character_details("What happened?")
    assert weighted["explicitly_addressed"] is False
    assert weighted["weighted_selection"] is True
    assert weighted["continuity_influenced"] is False


@pytest.mark.parametrize(
    "question",
    [
        "What happened?",
        "How does this work?",
        "Why is the radio quiet?",
        "Is anyone awake?",
        "It looks odd.",
        "What is next?",
    ],
)
def test_generic_independent_questions_do_not_use_continuity(
    monkeypatch: pytest.MonkeyPatch,
    question: str,
) -> None:
    provider = provider_without_api(monkeypatch)
    provider._record_validated_interaction(
        "Lister, tell me about breakfast.",
        [{"character": "Lister", "message": "There was curry."}],
    )
    details = provider.select_lead_character_details(question)
    assert details["continuity_influenced"] is False
    assert details["weighted_selection"] is True


@pytest.mark.parametrize(
    "question",
    [
        "Tell me more.",
        "Go on.",
        "What about that?",
        "You mentioned that earlier.",
        "Continue from that previous part.",
    ],
)
def test_genuine_followups_use_continuity(
    monkeypatch: pytest.MonkeyPatch,
    question: str,
) -> None:
    provider = provider_without_api(monkeypatch)
    provider._record_validated_interaction(
        "Lister, tell me about breakfast.",
        [{"character": "Lister", "message": "There was curry."}],
    )
    details = provider.select_lead_character_details(question)
    assert details["continuity_influenced"] is True
    assert details["lead_character"] == "Lister"
    assert details["reason"] == "genuine_conversation_continuity"


def test_seeded_10000_independent_selections_match_effective_weights(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = provider_without_api(monkeypatch)
    provider._rng = random.Random(1964)
    counts = {character: 0 for character in (
        "Rimmer", "Lister", "Kryten", "Cat", "Holly", "Ace"
    )}
    for _ in range(10000):
        details = provider.select_lead_character_details(
            "What is happening in Cargo Bay Nine?"
        )
        counts[details["lead_character"]] += 1

    expected = {
        "Rimmer": provider.character_weights["rimmer"],
        "Lister": provider.character_weights["lister"],
        "Kryten": provider.character_weights["kryten"],
        "Cat": provider.character_weights["cat"],
        "Holly": provider.character_weights["holly"],
        "Ace": provider.character_weights["ace"],
    }
    for character, probability in expected.items():
        observed = counts[character] / 10000
        assert abs(observed - probability) < 0.01


def test_holly_and_ace_are_not_selected_consecutively_as_undirected_leads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = provider_without_api(monkeypatch)
    provider._rng = random.Random(7)
    provider._record_validated_interaction(
        "An unusual question.",
        [{"character": "Ace", "message": "I handled it."}],
    )
    counts = {character: 0 for character in (
        "Rimmer", "Lister", "Kryten", "Cat", "Holly", "Ace"
    )}
    for _ in range(100):
        details = provider.select_lead_character_details(
            "How did the cargo door behave?"
        )
        counts[details["lead_character"]] += 1
        assert details["lead_character"] != "Ace"
    assert counts["Ace"] == 0


@pytest.mark.parametrize(
    "weights",
    [
        {"rimmer": -1},
        {"rimmer": 1, "unknown": 2},
        {"rimmer": 0, "lister": 0, "kryten": 0,
         "cat": 0, "holly": 0, "ace": 0},
        {"rimmer": "not-a-number"},
        {"rimmer": True},
    ],
)
def test_invalid_character_weights_are_rejected(
    weights: dict,
) -> None:
    with pytest.raises(ComedyProviderError):
        OpenAIComedyProvider._normalize_character_weights(weights)


def test_response_count_weights_are_used_as_preferences(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = provider_without_api(monkeypatch)
    provider._rng = random.Random(12345)
    counts = [
        provider.select_character_reply_count()
        for _ in range(1000)
    ]
    distribution = {
        count: counts.count(count) / len(counts)
        for count in (1, 2, 3)
    }
    assert 0.23 <= distribution[1] <= 0.27
    assert 0.48 <= distribution[2] <= 0.52
    assert 0.23 <= distribution[3] <= 0.27


def test_selection_instruction_prefers_without_exact_count(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = provider_without_api(monkeypatch)
    instruction = provider._selection_instruction("Lister", 2)
    assert "preferred exchange size is 2" in instruction
    assert "Produce exactly" not in instruction
    assert "Lister must speak first" in instruction
    assert "Supporting-character weighted preferences" in instruction


@pytest.mark.parametrize(
    "weights",
    [
        {1: -1, 2: 50, 3: 25},
        {1: 0, 2: 0, 3: 0},
        {1: "bad", 2: 50, 3: 25},
    ],
)
def test_invalid_response_count_weights_are_rejected(weights: dict) -> None:
    with pytest.raises(ComedyProviderError):
        OpenAIComedyProvider._normalize_response_count_weights(weights)


def test_local_time_context_is_timezone_labeled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = provider_without_api(monkeypatch)
    context = provider.get_local_time_context()
    assert "America/Chicago" in context
    assert "CONFIGURED LOCAL TIME CONTEXT" in context


def test_lead_preference_and_appearance_counters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = provider_without_api(monkeypatch)
    payload = {
        "replies": [
            {"character": "Lister", "message": "One."},
            {"character": "Rimmer", "message": "Two."},
        ]
    }
    updated = provider._apply_lead_preference(payload, "Rimmer", 2)
    assert [reply["character"] for reply in updated["replies"]] == [
        "Lister",
        "Rimmer",
    ]

    provider.character_appearance_counts["Rimmer"] = 1
    provider.character_appearance_counts["Lister"] = 2
    assert provider.get_character_appearance_counts()["Rimmer"] == 1
    provider.reset_character_appearance_counts()
    assert provider.get_character_appearance_counts() == {
        "Kryten": 0,
        "Rimmer": 0,
        "Lister": 0,
        "Cat": 0,
        "Holly": 0,
        "Ace": 0,
    }


def test_generated_exchange_is_preserved_when_selected_lead_differs(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    provider = provider_without_api(monkeypatch)
    payload = {
        "replies": [
            {"character": "Rimmer", "message": "I am in charge."},
            {"character": "Lister", "message": "Again."},
        ]
    }
    mock_create = Mock(
        return_value=SimpleNamespace(
            output_text=json.dumps(payload),
            usage=SimpleNamespace(
                input_tokens=10,
                output_tokens=10,
                total_tokens=20,
            ),
        )
    )
    provider.client = SimpleNamespace(
        responses=SimpleNamespace(create=mock_create)
    )

    with caplog.at_level(logging.INFO):
        result = provider.generate("Lister, settle the argument.")

    assert result["replies"][0]["character"] == "Rimmer"
    assert result["replies"][1]["character"] == "Lister"
    assert "Lead character mismatch: selected=Lister generated=Rimmer" in caplog.text


def test_generated_dialogue_is_never_relabelled(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = provider_without_api(monkeypatch)
    payload = {
        "replies": [
            {
                "character": "Rimmer",
                "message": "I applied for G0RIMMER, my excellent vanity call sign.",
            },
            {
                "character": "Lister",
                "message": "That explains the queue.",
            },
        ]
    }

    preserved = provider._apply_lead_preference(payload, "Ace", 2)

    assert preserved["replies"][0]["character"] == "Rimmer"
    assert preserved["replies"][0]["message"].startswith("I applied for G0RIMMER")
    assert preserved["replies"][1]["character"] == "Lister"


def test_supporting_instruction_uses_weights_and_discourages_repetition(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = provider_without_api(monkeypatch)
    provider.character_weights = {
        "rimmer": 0.25,
        "lister": 0.25,
        "kryten": 0.25,
        "cat": 0.12,
        "holly": 0.03,
        "ace": 0.10,
    }
    provider._record_validated_interaction(
        "Tell me a joke.",
        [
            {"character": "Rimmer", "message": "I led it."},
            {"character": "Lister", "message": "You followed it."},
        ],
    )
    provider._record_validated_interaction(
        "Another joke?",
        [
            {"character": "Rimmer", "message": "A second statement."},
            {"character": "Lister", "message": "A second punchline."},
        ],
    )
    instruction = provider._selection_instruction("Kryten", 2)
    assert "Kryten must speak first" in instruction
    assert "Supporting-character weighted preferences" in instruction
    assert "Rimmer and Lister exchanges are welcome" in instruction
    assert "Do not make Rimmer the subject" in instruction


def test_rimmer_lister_pair_is_welcome_but_formula_is_discouraged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = provider_without_api(monkeypatch)
    provider._record_validated_interaction(
        "A cargo problem.",
        [
            {"character": "Rimmer", "message": "I have assessed it."},
            {"character": "Lister", "message": "Naturally, badly."},
        ],
    )
    instruction = provider._selection_instruction("Rimmer", 2)
    assert "Rimmer and Lister exchanges are welcome" in instruction
    assert "Rimmer-Lister" not in instruction
    assert "Rimmer making a statement followed by Lister" in instruction


def test_conversation_history_request_roles(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = provider_without_api(monkeypatch)
    provider._record_validated_interaction(
        "Tell me a joke.",
        [{"character": "Lister", "message": "Already did."}],
    )
    request_input = provider._build_request_input("What about Rimmer?")

    assert request_input == [
        {"role": "user", "content": "Tell me a joke."},
        {"role": "assistant", "content": "Lister: Already did."},
        {"role": "user", "content": "What about Rimmer?"},
    ]


def test_history_limit_discards_oldest(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = provider_without_api(monkeypatch)
    provider.conversation_history_limit = 2
    provider._record_validated_interaction(
        "First", [{"character": "Lister", "message": "One"}]
    )
    provider._record_validated_interaction(
        "Second", [{"character": "Rimmer", "message": "Two"}]
    )
    provider._record_validated_interaction(
        "Third", [{"character": "Cat", "message": "Three"}]
    )

    history = provider.get_history()
    assert [interaction["user_message"] for interaction in history] == [
        "Second",
        "Third",
    ]


def test_clear_history(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = provider_without_api(monkeypatch)
    provider._record_validated_interaction(
        "Hello", [{"character": "Holly", "message": "Hi"}]
    )
    provider.clear_history()
    assert provider.get_history() == []


def test_invalid_exchange_not_added_to_history(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = provider_without_api(monkeypatch)
    with pytest.raises(ComedyProviderError):
        provider.validate_replies(
            {"replies": [{"character": "Unknown", "message": "No."}]}
        )
    assert provider.get_history() == []


def test_oversized_response_corrected_once(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = provider_without_api(monkeypatch)
    oversized_payload = {
        "replies": [
            {"character": "Lister", "message": "x" * 150}
        ]
    }
    corrected_payload = {
        "replies": [
            {"character": "Lister", "message": "Keep it short."}
        ]
    }
    mock_create = Mock(
        side_effect=[
            SimpleNamespace(
                output_text=json.dumps(oversized_payload),
                usage=SimpleNamespace(
                    input_tokens=10, output_tokens=20, total_tokens=30
                ),
            ),
            SimpleNamespace(
                output_text=__import__("json").dumps(corrected_payload),
                usage=SimpleNamespace(
                    input_tokens=5, output_tokens=6, total_tokens=11
                ),
            ),
        ]
    )
    provider.client = SimpleNamespace(
        responses=SimpleNamespace(create=mock_create)
    )

    result = provider.generate("Lister, explain it briefly")

    assert result["replies"] == [
        {"character": "Lister", "message": "Keep it short."}
    ]
    assert mock_create.call_count == 2
    assert result["usage"]["total_tokens"] == 41
    assert len(provider.get_history()) == 1


def test_correction_is_limited_to_two_attempts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = provider_without_api(monkeypatch)
    oversized_payload = {
        "replies": [{"character": "Rimmer", "message": "y" * 150}]
    }
    response = SimpleNamespace(
        output_text=__import__("json").dumps(oversized_payload),
        usage=SimpleNamespace(
            input_tokens=1, output_tokens=1, total_tokens=2
        ),
    )
    mock_create = Mock(side_effect=[response, response, response])
    provider.client = SimpleNamespace(
        responses=SimpleNamespace(create=mock_create)
    )

    with pytest.raises(ComedyProviderError):
        provider.generate("Make it brief")

    assert mock_create.call_count == 3
    assert provider.get_history() == []
