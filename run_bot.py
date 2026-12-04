from __future__ import annotations

import argparse
import asyncio
import hashlib
import logging
import os
import re
import sys
import time
import random
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import yaml

from providers.openai_provider import (
    ComedyProviderError,
    OpenAIComedyProvider,
)
from radio.meshcore_radio import (
    MeshCoreRadio,
    MeshCoreRadioError,
)


PROJECT_ROOT = Path(__file__).resolve().parent
CHARACTER_PREFIXES = ("Kryten:", "Rimmer:", "Lister:", "Cat:", "Holly:", "Ace:")


def _sanitize(value: object) -> str:
    text = str(value or "")
    return "".join(
        character if character.isprintable() and character not in "\r\n" else " "
        for character in text
    ).strip()


@dataclass(frozen=True)
class IncomingRequest:
    sender: str
    sender_key: str
    text: str
    channel_index: int
    timestamp: str


class RedDwarfBot:
    def __init__(
        self,
        radio: MeshCoreRadio,
        provider: OpenAIComedyProvider,
        channel_index: int,
        channel_name: str,
        radio_name: str,
        max_queue_size: int = 20,
        requests_per_minute: int = 10,
        transmission_delay_seconds: float = 2.0,
        transmission_enabled: bool = False,
        transmission_delay_min_seconds: float = 3.0,
        transmission_delay_max_seconds: float = 5.0,
        delay_rng: Callable[[], float] | None = None,
    ) -> None:
        self.radio = radio
        self.provider = provider
        self.channel_index = channel_index
        self.channel_name = channel_name
        self.radio_name = radio_name
        self.queue: asyncio.Queue[IncomingRequest] = asyncio.Queue(
            maxsize=max(1, max_queue_size)
        )
        self.requests_per_minute = max(1, requests_per_minute)
        self.transmission_delay_seconds = max(0.0, transmission_delay_seconds)
        self.transmission_delay_min_seconds = max(
            0.0,
            transmission_delay_min_seconds,
        )
        self.transmission_delay_max_seconds = max(
            self.transmission_delay_min_seconds,
            transmission_delay_max_seconds,
        )
        self._delay_rng = delay_rng or (
            lambda: random.uniform(
                self.transmission_delay_min_seconds,
                self.transmission_delay_max_seconds,
            )
        )
        self.transmission_enabled = transmission_enabled
        self._seen: deque[str] = deque(maxlen=200)
        self._own_fingerprints: deque[str] = deque(maxlen=100)
        self._worker_task: asyncio.Task[Any] | None = None
        self._last_api_request = 0.0

    async def start(self) -> None:
        if self._worker_task is not None:
            return
        self._worker_task = asyncio.create_task(
            self._process_queue(),
            name="reddwarffans-message-worker",
        )

    async def stop(self) -> None:
        if self._worker_task is not None:
            self._worker_task.cancel()
            await asyncio.gather(self._worker_task, return_exceptions=True)
            self._worker_task = None

    async def on_channel_message(self, payload: dict[str, Any]) -> None:
        channel_index = payload.get("channel_idx", payload.get("channel_index"))
        try:
            incoming_channel = int(channel_index)
        except (TypeError, ValueError):
            return
        if incoming_channel != self.channel_index:
            logging.debug(
                "Ignored channel message from unconfigured channel=%s",
                incoming_channel,
            )
            return

        raw_text = _sanitize(payload.get("text", ""))
        if not raw_text:
            return
        payload_sender = _sanitize(
            payload.get("sender")
            or payload.get("sender_name")
            or payload.get("adv_name")
        )
        if payload_sender.casefold() == self.radio_name.casefold():
            logging.debug("Ignored self incoming message.")
            return
        if raw_text.startswith(CHARACTER_PREFIXES):
            logging.debug("Ignored bot-generated character-prefixed message.")
            return

        sender, message = self._extract_sender_and_text(payload, raw_text)
        if self._is_own_message(sender, message):
            logging.debug("Ignored self or bot-generated incoming message.")
            return

        timestamp = str(
            payload.get("sender_timestamp", payload.get("recv_time", ""))
        )
        duplicate_key = "|".join(
            (
                sender.casefold(),
                timestamp,
                hashlib.sha256(message.encode("utf-8")).hexdigest(),
            )
        )
        if duplicate_key in self._seen:
            logging.debug("Ignored duplicate incoming message.")
            return
        self._seen.append(duplicate_key)

        request = IncomingRequest(
            sender=sender,
            sender_key=_sanitize(payload.get("pubkey_prefix")) or sender.casefold(),
            text=message,
            channel_index=incoming_channel,
            timestamp=timestamp,
        )
        try:
            self.queue.put_nowait(request)
        except asyncio.QueueFull:
            logging.warning(
                "Dropped incoming message: bounded queue is full.",
            )
            return

        logging.info(
            "Incoming channel=%s sender=%s text=%s",
            incoming_channel,
            sender,
            message,
        )

    def _extract_sender_and_text(
        self,
        payload: dict[str, Any],
        raw_text: str,
    ) -> tuple[str, str]:
        match = re.match(r"^([^:\r\n]{1,80}):\s*(.+)$", raw_text, re.DOTALL)
        if match:
            sender = _sanitize(match.group(1))
            message = _sanitize(match.group(2))
            if sender:
                return sender, message

        sender = _sanitize(
            payload.get("sender")
            or payload.get("sender_name")
            or payload.get("adv_name")
        )
        if not sender:
            sender = _sanitize(payload.get("pubkey_prefix")) or "Unknown"
        return sender, raw_text

    def _is_own_message(self, sender: str, message: str) -> bool:
        sender_normalized = sender.casefold()
        radio_name_normalized = self.radio_name.casefold()
        if sender_normalized and sender_normalized == radio_name_normalized:
            return True

        normalized_message = message.strip()
        if normalized_message.startswith(CHARACTER_PREFIXES):
            return True

        fingerprint = hashlib.sha256(
            normalized_message.casefold().encode("utf-8")
        ).hexdigest()
        return fingerprint in self._own_fingerprints

    async def _wait_for_api_slot(self) -> None:
        minimum_interval = 60.0 / self.requests_per_minute
        elapsed = time.monotonic() - self._last_api_request
        if elapsed < minimum_interval:
            await asyncio.sleep(minimum_interval - elapsed)

    async def _process_queue(self) -> None:
        while True:
            request = await self.queue.get()
            try:
                await self._process_request(request)
            except asyncio.CancelledError:
                raise
            except Exception as error:
                logging.error("Message processing failed: %s", _sanitize(error))
            finally:
                self.queue.task_done()

    async def _process_request(self, request: IncomingRequest) -> None:
        await self._wait_for_api_slot()
        user_message = f"{request.sender}: {request.text}"
        logging.info("Generating comedy for sender=%s", request.sender)
        started = time.perf_counter()

        try:
            result = await asyncio.to_thread(self.provider.generate, user_message)
        except ComedyProviderError as error:
            logging.error("Comedy API failure: %s", _sanitize(error))
            return
        except Exception as error:
            logging.error("Comedy API failure: %s", _sanitize(error))
            return
        finally:
            self._last_api_request = time.monotonic()

        elapsed = time.perf_counter() - started
        usage = result.get("usage", {})
        logging.info(
            "API response elapsed=%.3fs input_tokens=%s output_tokens=%s",
            elapsed,
            usage.get("input_tokens", 0),
            usage.get("output_tokens", 0),
        )

        replies = result.get("replies", [])
        for reply_index, reply in enumerate(replies):
            character = _sanitize(reply.get("character"))
            message = _sanitize(reply.get("message"))
            if not character or not message:
                continue

            final_message = f"{character}: {message}"
            normalized = OpenAIComedyProvider.normalize_ascii(final_message)
            byte_length = len(normalized.encode("ascii"))
            if byte_length > self.provider.max_message_length:
                logging.error(
                    "Skipped oversized generated reply: character=%s bytes=%s limit=%s",
                    character,
                    byte_length,
                    self.provider.max_message_length,
                )
                continue

            logging.info("Generated response: %s", normalized)
            if not self.transmission_enabled:
                logging.info("Transmission disabled; response was not sent.")
                continue

            fingerprint = hashlib.sha256(
                normalized.casefold().encode("utf-8")
            ).hexdigest()
            self._own_fingerprints.append(fingerprint)
            try:
                await self.radio.send_channel_message(
                    self.channel_index,
                    normalized,
                )
                logging.info(
                    "Transmission status: sent channel=%s bytes=%s",
                    self.channel_index,
                    byte_length,
                )
            except MeshCoreRadioError as error:
                logging.error("Transmission failed: %s", _sanitize(error))
                continue
            except Exception as error:
                logging.error("Transmission failed: %s", _sanitize(error))
                continue

            remaining_transmissions = sum(
                1
                for later_reply in replies[reply_index + 1 :]
                if isinstance(later_reply, dict)
                and later_reply.get("character")
                and later_reply.get("message")
            )
            if remaining_transmissions > 0:
                delay = float(self._delay_rng())
                logging.debug("Inter-message transmission delay=%.3fs", delay)
                await asyncio.sleep(delay)


def load_config(project_root: Path) -> dict[str, Any]:
    config_path = project_root / "config.yaml"
    with config_path.open("r", encoding="utf-8") as config_file:
        config = yaml.safe_load(config_file) or {}
    if not isinstance(config, dict):
        raise RuntimeError("config.yaml must contain a YAML mapping.")
    return config


async def async_main(
    port: str | None = None,
    radio_factory: Callable[..., Any] | None = None,
    provider_factory: Callable[..., Any] | None = None,
) -> int:
    config = load_config(PROJECT_ROOT)
    radio_config = config.get("radio", {})
    meshcore_config = radio_config.get("meshcore", {})
    bot_config = config.get("bot", {})

    if port is None:
        port = os.getenv("MESHCORE_PORT") or meshcore_config.get("serial_port")

    try:
        provider = (
            provider_factory(PROJECT_ROOT)
            if provider_factory
            else OpenAIComedyProvider(PROJECT_ROOT)
        )
    except ComedyProviderError as error:
        logging.error("Startup error: %s", _sanitize(error))
        return 1
    except Exception as error:
        logging.error("Startup error: %s", _sanitize(error))
        return 1

    radio = (
        radio_factory(
            serial_port=port,
            baud_rate=int(meshcore_config.get("baud_rate", 115200)),
            debug=bool(meshcore_config.get("debug", False)),
            project_root=PROJECT_ROOT,
        )
        if radio_factory
        else MeshCoreRadio(
            serial_port=port,
            baud_rate=int(meshcore_config.get("baud_rate", 115200)),
            debug=bool(meshcore_config.get("debug", False)),
            project_root=PROJECT_ROOT,
        )
    )

    bot: RedDwarfBot | None = None
    try:
        await radio.connect()
        device_info = await radio.refresh_device_info()
        channels = await radio.list_channels()
        configured_name = str(
            bot_config.get("channel_name", "#reddwarffans")
        ).strip()
        channel = next(
            (
                item
                for item in channels
                if str(item.get("name", "")).casefold()
                == configured_name.casefold()
            ),
            None,
        )
        if channel is None:
            raise MeshCoreRadioError(
                f"Configured channel {configured_name!r} was not found."
            )

        channel_index = int(channel["index"])
        radio_name = str(device_info.get("radio_name", "Unknown"))
        bot = RedDwarfBot(
            radio=radio,
            provider=provider,
            channel_index=channel_index,
            channel_name=configured_name,
            radio_name=radio_name,
            max_queue_size=int(bot_config.get("queue_size", 20)),
            requests_per_minute=int(bot_config.get("requests_per_minute", 10)),
            transmission_delay_seconds=float(
                bot_config.get(
                    "transmission_delay_seconds",
                    bot_config.get("transmission_delay_min_seconds", 3.0),
                )
            ),
            transmission_delay_min_seconds=float(
                bot_config.get("transmission_delay_min_seconds", 3.0)
            ),
            transmission_delay_max_seconds=float(
                bot_config.get("transmission_delay_max_seconds", 5.0)
            ),
            transmission_enabled=bool(
                radio_config.get("transmission_enabled", False)
            ),
        )
        radio.subscribe_channel_messages(bot.on_channel_message)
        await radio.start_auto_message_fetching()
        await bot.start()
        logging.info(
            "RedDwarfFans started: radio=%s channel=%s index=%s transmission=%s",
            radio_name,
            configured_name,
            channel_index,
            "enabled" if bot.transmission_enabled else "disabled",
        )

        while True:
            await asyncio.sleep(3600)
    except MeshCoreRadioError as error:
        logging.error("Startup error: %s", _sanitize(error))
        return 1
    except KeyboardInterrupt:
        logging.info("Shutdown requested.")
        return 0
    finally:
        if bot is not None:
            await bot.stop()
        if radio.is_connected:
            try:
                await radio.disconnect()
            except MeshCoreRadioError as error:
                logging.error("Disconnect failed: %s", _sanitize(error))


def configure_logging() -> None:
    config = load_config(PROJECT_ROOT)
    debug = config.get("debug", {})
    level_name = "DEBUG" if debug.get("enabled", False) else "INFO"
    logging.basicConfig(
        level=getattr(logging, level_name, logging.INFO),
        format="%(asctime)s %(levelname)s %(message)s",
        stream=sys.stdout,
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="RedDwarfFans MeshCore production bot",
    )
    parser.add_argument("--port", help="MeshCore USB serial port")
    args = parser.parse_args()
    configure_logging()
    try:
        return asyncio.run(async_main(args.port))
    except KeyboardInterrupt:
        logging.info("Shutdown requested.")
        return 0


if __name__ == "__main__":
    sys.exit(main())
