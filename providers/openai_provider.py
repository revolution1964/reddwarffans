from __future__ import annotations

import json
import logging
import math
import os
import random
import re
import time
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml
from dotenv import load_dotenv
from openai import OpenAI
from openai import OpenAIError


VALID_CHARACTERS = ("Kryten", "Rimmer", "Lister", "Cat", "Holly", "Ace")
DEFAULT_CHARACTER_WEIGHTS = {
    "rimmer": 25,
    "lister": 25,
    "kryten": 25,
    "cat": 15,
    "holly": 5,
    "ace": 5,
}
DEFAULT_RESPONSE_COUNT_WEIGHTS = {1: 25, 2: 50, 3: 25}

PUNCTUATION_TRANSLATION = str.maketrans(
    {
        "\u2018": "'",
        "\u2019": "'",
        "\u201a": "'",
        "\u201b": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u201e": '"',
        "\u201f": '"',
        "\u2010": "-",
        "\u2011": "-",
        "\u2012": "-",
        "\u2013": "-",
        "\u2014": "-",
        "\u2015": "-",
        "\u2026": "...",
        "\u00a0": " ",
    }
)


class ComedyProviderError(RuntimeError):
    pass


class OpenAIComedyProvider:
    def __init__(
        self,
        project_root: Path | None = None,
        rng: random.Random | None = None,
    ) -> None:
        self.project_root = project_root or Path(__file__).resolve().parent.parent
        load_dotenv(self.project_root / ".env")

        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise ComedyProviderError(
                "OPENAI_API_KEY is not configured. Add it to the environment or .env file."
            )

        self.config = self._load_config()
        openai_config = self.config.get("openai", {})
        radio_config = self.config.get("radio", {})
        comedy_config = self.config.get("comedy", {})

        self.model = str(openai_config.get("model", "gpt-5.4-mini"))
        self.conversation_history_enabled = bool(
            openai_config.get("conversation_history_enabled", False)
        )
        self.conversation_history_limit = int(
            openai_config.get("conversation_history_limit", 5)
        )
        if self.conversation_history_limit < 1:
            raise ComedyProviderError(
                "openai.conversation_history_limit must be at least 1."
            )
        self._conversation_history: list[dict[str, Any]] = []
        self.max_message_length = int(
            radio_config.get("max_message_length_bytes", 140)
        )
        self.max_character_replies = int(
            comedy_config.get("max_character_replies", 3)
        )
        self.ace_guest_probability = float(
            comedy_config.get("ace_guest_probability", 0.05)
        )
        if not 0 <= self.ace_guest_probability <= 1:
            raise ComedyProviderError(
                "comedy.ace_guest_probability must be between 0 and 1."
            )
        if not 1 <= self.max_character_replies <= 3:
            raise ComedyProviderError(
                "comedy.max_character_replies must be between 1 and 3."
            )
        self.character_weights = self._normalize_character_weights(
            self.config.get("character_weights", DEFAULT_CHARACTER_WEIGHTS)
        )
        self.response_count_weights = self._normalize_response_count_weights(
            self.config.get(
                "response_count_weights",
                DEFAULT_RESPONSE_COUNT_WEIGHTS,
            )
        )
        self.response_count_preferences = {
            count: 0 for count in (1, 2, 3)
        }
        self.response_count_actual = {count: 0 for count in (1, 2, 3)}
        self.local_timezone = str(
            self.config.get("local_time", {}).get("timezone", "UTC")
        )
        self._rng = rng or random.Random()
        self.character_appearance_counts = {
            character: 0 for character in VALID_CHARACTERS
        }
        self.last_returned_model_id = "unknown"
        logging.info(
            "Configured model=%s character_weights=%s "
            "response_count_weights=%s max_replies=%s "
            "history_enabled=%s history_limit=%s "
            "max_message_bytes=%s local_timezone=%s "
            "ace_guest_probability=%.3f "
            "OPENAI_MODEL_env_set=%s",
            self.model,
            {name: round(weight, 6) for name, weight in self.character_weights.items()},
            self.response_count_weights,
            self.max_character_replies,
            self.conversation_history_enabled,
            self.conversation_history_limit,
            self.max_message_length,
            self.local_timezone,
            self.ace_guest_probability,
            bool(os.getenv("OPENAI_MODEL")),
        )
        self.client = OpenAI(api_key=api_key)
        self._system_instruction = self._build_system_instruction()

    def _load_config(self) -> dict[str, Any]:
        config_path = self.project_root / "config.yaml"
        if not config_path.is_file():
            raise ComedyProviderError(f"Configuration file not found: {config_path}")

        with config_path.open("r", encoding="utf-8") as config_file:
            config = yaml.safe_load(config_file)
        if not isinstance(config, dict):
            raise ComedyProviderError("config.yaml must contain a YAML mapping.")
        return config

    def _build_system_instruction(self) -> str:
        parts = [
            (self.project_root / "prompts" / "director.txt").read_text(encoding="utf-8")
        ]
        for character in ("kryten", "rimmer", "lister", "cat", "holly", "ace"):
            profile_path = self.project_root / "characters" / f"{character}.txt"
            parts.append(profile_path.read_text(encoding="utf-8"))
        return "\n\n".join(part.strip() for part in parts if part.strip())

    @staticmethod
    def normalize_ascii(text: str) -> str:
        normalized = unicodedata.normalize("NFKC", text).translate(PUNCTUATION_TRANSLATION)
        return normalized.encode("ascii", "ignore").decode("ascii")

    def get_local_time_context(self) -> str:
        try:
            timezone = ZoneInfo(self.local_timezone)
            now = datetime.now(timezone)
            zone_label = now.tzname() or self.local_timezone
            return (
                "CONFIGURED LOCAL TIME CONTEXT: "
                f"{now.strftime('%A, %B %d, %Y at %H:%M')} "
                f"{zone_label} ({self.local_timezone}). "
                "Use this timezone only as the configured operator context; "
                "do not claim that it is known unless the operator asks."
            )
        except (ZoneInfoNotFoundError, ValueError):
            return (
                "CONFIGURED LOCAL TIME CONTEXT: timezone "
                f"{self.local_timezone!r} is invalid or unavailable."
            )

    def clear_history(self) -> None:
        self._conversation_history.clear()

    def reset_character_appearance_counts(self) -> None:
        for character in VALID_CHARACTERS:
            self.character_appearance_counts[character] = 0
        for count in (1, 2, 3):
            self.response_count_preferences[count] = 0
            self.response_count_actual[count] = 0

    def get_character_appearance_counts(self) -> dict[str, int]:
        return self.character_appearance_counts.copy()

    def get_response_count_actual(self) -> dict[int, int]:
        return getattr(
            self,
            "response_count_actual",
            {count: 0 for count in (1, 2, 3)},
        ).copy()

    def get_response_count_preferences(self) -> dict[int, int]:
        return self.response_count_preferences.copy()

    @staticmethod
    def _normalize_response_count_weights(config: Any) -> dict[int, float]:
        if not isinstance(config, dict):
            raise ComedyProviderError(
                "response_count_weights must be a YAML mapping."
            )
        normalized: dict[int, float] = {}
        for count in (1, 2, 3):
            value = config.get(count, config.get(str(count)))
            if value is None:
                raise ComedyProviderError(
                    f"response_count_weights.{count} must be configured."
                )
            if isinstance(value, bool):
                raise ComedyProviderError(
                    f"response_count_weights.{count} must be a number."
                )
            try:
                numeric_value = float(value)
            except (TypeError, ValueError) as error:
                raise ComedyProviderError(
                    f"response_count_weights.{count} must be a number."
                ) from error
            if numeric_value < 0 or not math.isfinite(numeric_value):
                raise ComedyProviderError(
                    f"response_count_weights.{count} must be non-negative and finite."
                )
            normalized[count] = numeric_value
        if sum(normalized.values()) <= 0:
            raise ComedyProviderError(
                "response_count_weights must have at least one positive weight."
            )
        total = sum(normalized.values())
        return {count: value / total for count, value in normalized.items()}

    @staticmethod
    def _normalize_character_weights(config: Any) -> dict[str, float]:
        if not isinstance(config, dict):
            raise ComedyProviderError("character_weights must be a YAML mapping.")

        allowed = set(DEFAULT_CHARACTER_WEIGHTS)
        unknown = set(config) - allowed
        if unknown:
            raise ComedyProviderError(
                "character_weights contains unknown characters: "
                + ", ".join(sorted(str(name) for name in unknown))
                + "."
            )

        normalized: dict[str, float] = {}
        for character in DEFAULT_CHARACTER_WEIGHTS:
            value = config.get(character, DEFAULT_CHARACTER_WEIGHTS[character])
            if isinstance(value, bool):
                raise ComedyProviderError(
                    f"character_weights.{character} must be a number."
                )
            try:
                numeric_value = float(value)
            except (TypeError, ValueError) as error:
                raise ComedyProviderError(
                    f"character_weights.{character} must be a number."
                ) from error
            if numeric_value < 0:
                raise ComedyProviderError(
                    f"character_weights.{character} must not be negative."
                )
            if not math.isfinite(numeric_value):
                raise ComedyProviderError(
                    f"character_weights.{character} must be finite."
                )
            normalized[character] = numeric_value

        total = sum(normalized.values())
        if total <= 0:
            raise ComedyProviderError(
                "character_weights must have at least one positive weight."
            )
        return {
            character: value / total
            for character, value in normalized.items()
        }

    def select_lead_character(self, user_message: str) -> str:
        details = self.select_lead_character_details(user_message)
        return details["lead_character"]

    def select_lead_character_details(
        self,
        user_message: str,
    ) -> dict[str, Any]:
        text = user_message.casefold()
        if re.search(r"\bace(?:\s+rimmer)?\b", text):
            return {
                "lead_character": "Ace",
                "explicitly_addressed": True,
                "weighted_selection": False,
                "continuity_influenced": False,
                "reason": "explicit_character",
            }

        explicit = (
            ("Rimmer", r"\brimmer\b"),
            ("Lister", r"\blister\b"),
            ("Kryten", r"\bkryten\b"),
            ("Cat", r"\bcat\b"),
            ("Holly", r"\bholly\b"),
        )
        for character, pattern in explicit:
            if re.search(pattern, text):
                return {
                    "lead_character": character,
                    "explicitly_addressed": True,
                    "weighted_selection": False,
                    "continuity_influenced": False,
                    "reason": "explicit_character",
                }

        genuine_followup_patterns = (
            r"\b(tell me more|continue|carry on|go on)\b",
            r"\bwhat about (that|this|the same|those|it)\b",
            r"\b(you (said|mentioned)|you were (saying|talking))\b",
            r"\b(from|in) (that|the previous|your earlier)\b",
            r"\b(earlier|before that|previously)\b",
            r"\b(same one|that one|this one)\b",
        )
        if self._conversation_history and any(
            re.search(pattern, text)
            for pattern in genuine_followup_patterns
        ):
            recent_replies = self._conversation_history[-1].get("replies", [])
            if recent_replies:
                lead = str(recent_replies[0].get("character", "Rimmer"))
                return {
                    "lead_character": lead,
                    "explicitly_addressed": False,
                    "weighted_selection": False,
                    "continuity_influenced": True,
                    "reason": "genuine_conversation_continuity",
                }

        recent_lead = None
        if self._conversation_history:
            recent_replies = self._conversation_history[-1].get("replies", [])
            if recent_replies:
                recent_lead = str(recent_replies[0].get("character", "")).casefold()

        active_weights = {}
        for character_name in ("rimmer", "lister", "kryten", "cat", "holly", "ace"):
            weight = self.character_weights[character_name]
            if recent_lead == character_name and character_name in {"holly", "ace"}:
                weight = 0.0
            active_weights[character_name] = weight
        active_total = sum(active_weights.values())
        if active_total <= 0:
            active_weights = dict(self.character_weights)
            active_total = sum(active_weights.values())

        roll = self._rng.random() * active_total
        cumulative = 0.0
        for character_name in ("rimmer", "lister", "kryten", "cat", "holly", "ace"):
            cumulative += active_weights[character_name]
            if roll < cumulative:
                return {
                    "lead_character": character_name.title(),
                    "explicitly_addressed": False,
                    "weighted_selection": True,
                    "continuity_influenced": False,
                    "reason": (
                        "weighted_selection_suppressed_holly_ace"
                        if recent_lead in {"holly", "ace"}
                        else "weighted_selection"
                    ),
                }
        return {
            "lead_character": "Rimmer",
            "explicitly_addressed": False,
            "weighted_selection": True,
            "continuity_influenced": False,
            "reason": (
                "weighted_selection_suppressed_holly_ace"
                if recent_lead in {"holly", "ace"}
                else "weighted_selection"
            ),
        }

    def select_character_reply_count(self) -> int:
        roll = self._rng.random()
        cumulative = 0.0
        for count in (1, 2, 3):
            cumulative += self.response_count_weights[count]
            if roll < cumulative:
                return count
        return 2

    def _selection_instruction(
        self,
        lead_character: str,
        reply_count: int,
    ) -> str:
        supporting_weights = {
            character: weight
            for character, weight in (
                ("Kryten", self.character_weights["kryten"]),
                ("Rimmer", self.character_weights["rimmer"]),
                ("Lister", self.character_weights["lister"]),
                ("Cat", self.character_weights["cat"]),
                ("Holly", self.character_weights["holly"]),
                ("Ace", self.character_weights["ace"]),
            )
            if character != lead_character
        }
        supporting_order = ", ".join(
            f"{character}={weight:.3f}"
            for character, weight in sorted(
                supporting_weights.items(),
                key=lambda item: item[1],
                reverse=True,
            )
        )

        recent_pairs: dict[frozenset[str], int] = {}
        recent_characters: list[str] = []
        for interaction in reversed(self._conversation_history[-5:]):
            reply_characters = [
                reply["character"]
                for reply in interaction.get("replies", [])
                if reply.get("character")
            ]
            recent_characters.extend(reply_characters)
            for left_index, left in enumerate(reply_characters):
                for right in reply_characters[left_index + 1 :]:
                    if left != right:
                        pair = frozenset((left, right))
                        recent_pairs[pair] = recent_pairs.get(pair, 0) + 1

        repeated_pairs = [
            "-".join(sorted(pair))
            for pair, count in sorted(recent_pairs.items())
            if count >= 2
            and frozenset(pair) != frozenset(("Rimmer", "Lister"))
        ]
        pair_guidance = (
            "Avoid these recently repeated pairings: "
            + ", ".join(repeated_pairs)
            + ". "
            if repeated_pairs
            else ""
        )
        recent_guidance = (
            "Recent characters: "
            + ", ".join(recent_characters[-10:])
            + ". "
            if recent_characters
            else ""
        )

        return (
            "SELECTION DIRECTIVE: "
            f"The lead speaking character is {lead_character}. "
            f"{lead_character} must speak first in this ordinary exchange. "
            "Explicitly addressed characters and genuine follow-up continuity "
            "take precedence over weighted preferences. "
            f"The preferred exchange size is {reply_count} character reply"
            f"{'s' if reply_count != 1 else ''}. "
            "For this preference only, return one, two or three replies according "
            "to comedic quality. Supporting-character weighted preferences are "
            f"{supporting_order}. Use supporting characters naturally, not merely "
            "to fill a quota. Rimmer and Lister exchanges are welcome and should "
            "include varied leads, setups and relationships. Discourage the repetitive "
            "formula of Rimmer making a statement followed by Lister delivering a "
            "sarcastic punchline. "
            "Do not make Rimmer the subject of every joke. Create humour from each "
            "character's own personality, experience, weakness and relationships, "
            "and allow exchanges that do not involve Rimmer or Lister. "
            + pair_guidance
            + recent_guidance
            + "Keep Holly and Ace occasional. "
            "Preserve safety overrides and real-world disclosure requirements."
        )

    @staticmethod
    def _apply_lead_preference(
        payload: Any,
        lead_character: str,
        reply_count: int,
    ) -> Any:
        if not isinstance(payload, dict) or not isinstance(payload.get("replies"), list):
            return payload
        replies = payload["replies"][:reply_count]
        if not replies:
            return payload

        lead_index = next(
            (
                index
                for index, reply in enumerate(replies)
                if isinstance(reply, dict) and reply.get("character") == lead_character
            ),
            None,
        )
        if lead_index is not None:
            lead_reply = replies.pop(lead_index)
            replies.insert(0, lead_reply)
        else:
            first = replies[0]
            if isinstance(first, dict):
                first = first.copy()
                first["character"] = lead_character
                replies[0] = first

        updated = payload.copy()
        updated["replies"] = replies
        return updated

    def get_history(self) -> list[dict[str, Any]]:
        return [interaction.copy() for interaction in self._conversation_history]

    def _build_request_input(self, user_message: str) -> list[dict[str, str]]:
        request_input: list[dict[str, str]] = []
        if self.conversation_history_enabled:
            for interaction in self._conversation_history:
                request_input.append(
                    {"role": "user", "content": interaction["user_message"]}
                )
                assistant_content = "\n".join(
                    f'{reply["character"]}: {reply["message"]}'
                    for reply in interaction["replies"]
                )
                request_input.append(
                    {"role": "assistant", "content": assistant_content}
                )
        request_input.append({"role": "user", "content": user_message})
        return request_input

    def _record_validated_interaction(
        self, user_message: str, replies: list[dict[str, str]]
    ) -> None:
        if not self.conversation_history_enabled:
            return
        self._conversation_history.append(
            {
                "user_message": user_message,
                "replies": [reply.copy() for reply in replies],
            }
        )
        while len(self._conversation_history) > self.conversation_history_limit:
            self._conversation_history.pop(0)

    def generate(self, user_message: str) -> dict[str, Any]:
        started = time.perf_counter()
        total_usage = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
        lead_selection = self.select_lead_character_details(user_message)
        lead_character = lead_selection["lead_character"]
        reply_count = self.select_character_reply_count()
        selection_instruction = self._selection_instruction(
            lead_character,
            reply_count,
        )
        self.response_count_preferences[reply_count] += 1
        local_time_context = self.get_local_time_context()
        logging.info(
            "Comedy selection: explicit=%s lead_weighted=%s "
            "continuity=%s weighted_lead=%s preferred_count=%s "
            "requested_model=%s",
            lead_selection["explicitly_addressed"],
            lead_selection["weighted_selection"],
            lead_selection["continuity_influenced"],
            lead_character,
            reply_count,
            self.model,
        )

        response = self._create_exchange_request(
            instructions=(
                self._system_instruction
                + "\n\n"
                + selection_instruction
                + "\n"
                + local_time_context
            ),
            request_input=self._build_request_input(user_message),
        )
        total_usage = self._add_usage(total_usage, self._usage_from_response(response))

        payload = self._parse_response_payload(response)
        generated_lead = None
        if (
            isinstance(payload, dict)
            and isinstance(payload.get("replies"), list)
            and payload["replies"]
            and isinstance(payload["replies"][0], dict)
        ):
            generated_lead = payload["replies"][0].get("character")
        if generated_lead and generated_lead != lead_character:
            logging.info(
                "Lead character mismatch: selected=%s generated=%s",
                lead_character,
                generated_lead,
            )
        payload = self._apply_lead_preference(
            payload,
            lead_character,
            reply_count,
        )
        replies = self._validate_or_request_correction(
            payload=payload,
            user_message=user_message,
            started=started,
            total_usage=total_usage,
            lead_character=lead_character,
            reply_count=reply_count,
        )
        for reply in replies:
            character = reply["character"]
            self.character_appearance_counts[character] += 1
        self.response_count_actual[len(replies)] += 1
        logging.info(
            "Comedy result: characters=%s actual_count=%s preferred_count=%s",
            [reply["character"] for reply in replies],
            len(replies),
            reply_count,
        )
        logging.debug(
            "Character appearances: %s",
            self.character_appearance_counts,
        )
        self._record_validated_interaction(user_message, replies)
        elapsed = time.perf_counter() - started
        usage = total_usage
        return {
            "replies": replies,
            "elapsed_seconds": elapsed,
            "usage": usage,
            "requested_model": self.model,
            "returned_model": getattr(self, "last_returned_model_id", "unknown"),
            "lead_character": lead_character,
            "generated_lead_character": generated_lead,
            "lead_character_mismatch": bool(
                generated_lead and generated_lead != lead_character
            ),
            "selection_reason": lead_selection.get("reason", "fallback"),
            "preferred_response_count": reply_count,
            "actual_response_count": len(replies),
            "characters": [reply["character"] for reply in replies],
        }

    def _text_format(self) -> dict[str, Any]:
        return {
            "format": {
                "type": "json_schema",
                "name": "reddwarffans_exchange",
                "strict": True,
                "schema": {
                    "type": "object",
                    "properties": {
                        "replies": {
                            "type": "array",
                            "minItems": 1,
                            "maxItems": self.max_character_replies,
                            "items": {
                                "type": "object",
                                "properties": {
                                    "character": {
                                        "type": "string",
                                        "enum": list(VALID_CHARACTERS),
                                    },
                                    "message": {"type": "string"},
                                },
                                "required": ["character", "message"],
                                "additionalProperties": False,
                            },
                        }
                    },
                    "required": ["replies"],
                    "additionalProperties": False,
                },
            }
        }

    def _create_exchange_request(
        self,
        instructions: str,
        request_input: list[dict[str, str]],
    ) -> Any:
        try:
            response = self.client.responses.create(
                model=self.model,
                instructions=instructions,
                input=request_input,
                text=self._text_format(),
                store=False,
            )
            returned_model = getattr(response, "model", None) or "unknown"
            self.last_returned_model_id = str(returned_model)
            logging.info(
                "API model: requested=%s returned=%s",
                self.model,
                returned_model,
            )
            return response
        except OpenAIError as error:
            raise ComedyProviderError(f"OpenAI request failed: {error}") from error
        except Exception as error:
            raise ComedyProviderError(f"OpenAI request failed: {error}") from error

    @staticmethod
    def _parse_response_payload(response: Any) -> Any:
        try:
            return json.loads(response.output_text)
        except (AttributeError, json.JSONDecodeError, TypeError) as error:
            raise ComedyProviderError("OpenAI returned invalid JSON output.") from error

    def _oversized_replies(self, payload: Any) -> list[dict[str, str]]:
        if not isinstance(payload, dict) or not isinstance(payload.get("replies"), list):
            return []

        oversized: list[dict[str, str]] = []
        for reply in payload["replies"]:
            if not isinstance(reply, dict):
                continue
            character = reply.get("character")
            message = reply.get("message")
            if character not in VALID_CHARACTERS or not isinstance(message, str):
                continue
            normalized_message = self.normalize_ascii(message).strip()
            prefixed = f"{character}: {normalized_message}"
            if len(prefixed.encode("ascii")) > self.max_message_length:
                oversized.append(
                    {"character": character, "message": normalized_message}
                )
        return oversized

    def _validate_or_request_correction(
        self,
        payload: Any,
        user_message: str,
        started: float,
        total_usage: dict[str, int],
        lead_character: str,
        reply_count: int,
    ) -> list[dict[str, str]]:
        try:
            replies = self.validate_replies(payload)
            return replies
        except ComedyProviderError as error:
            oversized = self._oversized_replies(payload)
            if not oversized:
                raise

        current_payload = payload
        for _ in range(2):
            oversized = self._oversized_replies(current_payload)
            correction_input = self._build_request_input(user_message)
            correction_input.append(
                {"role": "assistant", "content": json.dumps(current_payload)}
            )
            correction_input.append(
                {
                    "role": "user",
                    "content": (
                        "Correct this structured exchange. Shorten only the oversized "
                        "dialogue while preserving each character, meaning and humour. "
                        "Each character prefix and dialogue must fit within "
                        f"{self.max_message_length} ASCII bytes. Oversized replies: "
                        f"{json.dumps(oversized)}"
                    ),
                }
            )
            response = self._create_exchange_request(
                instructions=(
                    self._system_instruction
                    + "\n\nCORRECTION REQUEST: Return a complete valid JSON "
                    "exchange with every reply shortened to the configured byte "
                    "limit. Do not truncate words or punchlines; rewrite them "
                    "concisely and preserve the characters and humour.\n"
                    + self._selection_instruction(lead_character, reply_count)
                ),
                request_input=correction_input,
            )
            total_usage.update(
                self._add_usage(
                    total_usage,
                    self._usage_from_response(response),
                )
            )
            current_payload = self._parse_response_payload(response)
            corrected_generated_lead = None
            if (
                isinstance(current_payload, dict)
                and isinstance(current_payload.get("replies"), list)
                and current_payload["replies"]
                and isinstance(current_payload["replies"][0], dict)
            ):
                corrected_generated_lead = current_payload["replies"][0].get("character")
            if corrected_generated_lead and corrected_generated_lead != lead_character:
                logging.info(
                    "Lead character mismatch: selected=%s generated=%s (correction)",
                    lead_character,
                    corrected_generated_lead,
                )
            current_payload = self._apply_lead_preference(
                current_payload,
                lead_character,
                reply_count,
            )
            try:
                replies = self.validate_replies(current_payload)
                return replies
            except ComedyProviderError as correction_error:
                if not self._oversized_replies(current_payload):
                    raise correction_error

        raise ComedyProviderError(
            "OpenAI replies still exceeded the configured byte limit after "
            "two corrective attempts."
        )

    def validate_replies(self, payload: Any) -> list[dict[str, str]]:
        if not isinstance(payload, dict) or not isinstance(payload.get("replies"), list):
            raise ComedyProviderError("OpenAI returned an invalid replies structure.")

        replies = payload["replies"]
        if not 1 <= len(replies) <= self.max_character_replies:
            raise ComedyProviderError(
                "OpenAI returned outside the configured character reply limit."
            )

        validated: list[dict[str, str]] = []
        for reply in replies:
            if not isinstance(reply, dict):
                raise ComedyProviderError("OpenAI returned an invalid reply.")

            character = reply.get("character")
            message = reply.get("message")
            if character not in VALID_CHARACTERS:
                raise ComedyProviderError("OpenAI returned an invalid character name.")
            if not isinstance(message, str) or not message.strip():
                raise ComedyProviderError("OpenAI returned an empty dialogue message.")

            normalized_message = self.normalize_ascii(message).strip()
            if not normalized_message:
                raise ComedyProviderError("Dialogue became empty after ASCII normalization.")

            prefixed = f"{character}: {normalized_message}"
            byte_length = len(prefixed.encode("ascii"))
            if byte_length > self.max_message_length:
                raise ComedyProviderError(
                    f"{character}'s reply exceeds the configured "
                    f"{self.max_message_length}-byte limit."
                )

            validated.append({"character": character, "message": normalized_message})

        return validated

    @staticmethod
    def _usage_from_response(response: Any) -> dict[str, int]:
        usage = getattr(response, "usage", None)
        if usage is None:
            return {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}

        input_tokens = getattr(usage, "input_tokens", 0) or 0
        output_tokens = getattr(usage, "output_tokens", 0) or 0
        total_tokens = getattr(usage, "total_tokens", input_tokens + output_tokens) or (
            input_tokens + output_tokens
        )
        return {
            "input_tokens": int(input_tokens),
            "output_tokens": int(output_tokens),
            "total_tokens": int(total_tokens),
        }

    @staticmethod
    def _add_usage(
        current: dict[str, int], addition: dict[str, int]
    ) -> dict[str, int]:
        return {
            "input_tokens": current["input_tokens"] + addition["input_tokens"],
            "output_tokens": current["output_tokens"] + addition["output_tokens"],
            "total_tokens": current["total_tokens"] + addition["total_tokens"],
        }
