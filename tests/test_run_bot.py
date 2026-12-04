from __future__ import annotations

import asyncio
import pytest

from providers.openai_provider import ComedyProviderError
from run_bot import RedDwarfBot, async_main


class MockRadio:
    def __init__(self) -> None:
        self.sent = []
        self.is_connected = True

    async def send_channel_message(self, channel_index: int, message: str):
        self.sent.append((channel_index, message))
        return {"sent": True}


class MockProvider:
    def __init__(self, replies=None, error=None) -> None:
        self.replies = replies or [{"character": "Lister", "message": "Hello."}]
        self.error = error
        self.max_message_length = 140
        self.generated = []

    def generate(self, user_message: str):
        self.generated.append(user_message)
        if self.error:
            raise self.error
        return {
            "replies": self.replies,
            "elapsed_seconds": 0.01,
            "usage": {
                "input_tokens": 10,
                "output_tokens": 5,
                "total_tokens": 15,
            },
        }


def make_bot(
    *,
    radio=None,
    provider=None,
    queue_size=20,
    transmission_enabled=True,
) -> RedDwarfBot:
    return RedDwarfBot(
        radio=radio or MockRadio(),
        provider=provider or MockProvider(),
        channel_index=3,
        channel_name="#reddwarffans",
        radio_name="RedDwarfFans",
        max_queue_size=queue_size,
        requests_per_minute=600,
        transmission_delay_seconds=0,
        transmission_enabled=transmission_enabled,
        transmission_delay_min_seconds=0,
        transmission_delay_max_seconds=0,
        delay_rng=lambda: 0,
    )


@pytest.mark.asyncio
async def test_wrong_channel_is_filtered() -> None:
    bot = make_bot()
    await bot.on_channel_message(
        {
            "channel_idx": 0,
            "pubkey_prefix": "aabbcc",
            "text": "Public message",
            "sender_timestamp": 100,
        }
    )
    assert bot.queue.empty()


@pytest.mark.asyncio
async def test_self_message_and_bot_loop_are_filtered() -> None:
    bot = make_bot()
    await bot.on_channel_message(
        {
            "channel_idx": 3,
            "sender_name": "RedDwarfFans",
            "text": "Lister: Echo",
            "sender_timestamp": 101,
        }
    )
    await bot.on_channel_message(
        {
            "channel_idx": 3,
            "sender_name": "Someone",
            "text": "Kryten: We are a bot.",
            "sender_timestamp": 102,
        }
    )
    assert bot.queue.empty()


@pytest.mark.asyncio
async def test_duplicate_message_is_filtered() -> None:
    bot = make_bot()
    payload = {
        "channel_idx": 3,
        "text": "Smoke (WB7WRW): Hello",
        "sender_timestamp": 103,
        "pubkey_prefix": "112233",
    }
    await bot.on_channel_message(payload)
    await bot.on_channel_message(payload)
    assert bot.queue.qsize() == 1
    request = bot.queue.get_nowait()
    assert request.sender == "Smoke (WB7WRW)"
    assert request.text == "Hello"
    bot.queue.task_done()


@pytest.mark.asyncio
async def test_20_repeated_test_messages_are_not_suppressed_when_timestamps_differ() -> None:
    bot = make_bot(queue_size=20)
    for index in range(20):
        await bot.on_channel_message(
            {
                "channel_idx": 3,
                "text": "test",
                "sender_timestamp": 200 + index,
                "pubkey_prefix": "112233",
            }
        )
    assert bot.queue.qsize() == 20


@pytest.mark.asyncio
async def test_actual_duplicate_rf_packet_is_still_suppressed() -> None:
    bot = make_bot()
    payload = {
        "channel_idx": 3,
        "text": "test",
        "sender_timestamp": 250,
        "pubkey_prefix": "112233",
    }
    await bot.on_channel_message(payload)
    await bot.on_channel_message(payload)
    assert bot.queue.qsize() == 1


@pytest.mark.asyncio
async def test_api_rate_limit_wait_is_enforced(monkeypatch) -> None:
    bot = make_bot()
    bot.requests_per_minute = 60
    bot._last_api_request = 100.0

    sleeps = []
    monkeypatch.setattr("run_bot.time.monotonic", lambda: 100.5)
    monkeypatch.setattr(
        "run_bot.asyncio.sleep",
        lambda delay: _capture_sleep(sleeps, delay),
    )

    await bot._wait_for_api_slot()
    assert len(sleeps) == 1
    assert 0.49 <= sleeps[0] <= 0.51


async def _capture_sleep(sleeps: list[float], delay: float) -> None:
    sleeps.append(delay)


@pytest.mark.asyncio
async def test_queue_limit_drops_overflow() -> None:
    bot = make_bot(queue_size=1)
    await bot.on_channel_message(
        {
            "channel_idx": 3,
            "text": "Smoke (WB7WRW): One",
            "sender_timestamp": 104,
        }
    )
    await bot.on_channel_message(
        {
            "channel_idx": 3,
            "text": "Smoke (WB7WRW): Two",
            "sender_timestamp": 105,
        }
    )
    assert bot.queue.qsize() == 1
    request = bot.queue.get_nowait()
    assert request.text == "One"
    bot.queue.task_done()


def test_multi_message_delay_bounds() -> None:
    bot = RedDwarfBot(
        radio=MockRadio(),
        provider=MockProvider(),
        channel_index=3,
        channel_name="#reddwarffans",
        radio_name="RedDwarfFans",
        transmission_delay_min_seconds=3.0,
        transmission_delay_max_seconds=5.0,
        delay_rng=lambda: 4.25,
    )
    assert bot._delay_rng() == 4.25
    assert bot.transmission_delay_min_seconds == 3.0
    assert bot.transmission_delay_max_seconds == 5.0


@pytest.mark.asyncio
async def test_end_to_end_mocked_response_is_sent_in_generated_order() -> None:
    radio = MockRadio()
    provider = MockProvider(
        [
            {"character": "Lister", "message": "First."},
            {"character": "Rimmer", "message": "Second."},
        ]
    )
    bot = make_bot(radio=radio, provider=provider)
    await bot.on_channel_message(
        {
            "channel_idx": 3,
            "text": "Smoke (WB7WRW): Hello",
            "sender_timestamp": 106,
        }
    )

    await bot.start()
    await bot.queue.join()
    await bot.stop()

    assert provider.generated == ["Smoke (WB7WRW): Hello"]
    assert radio.sent == [
        (3, "Lister: First."),
        (3, "Rimmer: Second."),
    ]


@pytest.mark.asyncio
async def test_oversized_response_is_not_transmitted() -> None:
    radio = MockRadio()
    provider = MockProvider(
        [{"character": "Lister", "message": "x" * 140}]
    )
    bot = make_bot(radio=radio, provider=provider)
    await bot.on_channel_message(
        {
            "channel_idx": 3,
            "text": "Smoke (WB7WRW): Hello",
            "sender_timestamp": 107,
        }
    )

    await bot.start()
    await bot.queue.join()
    await bot.stop()
    assert radio.sent == []


@pytest.mark.asyncio
async def test_api_failure_is_logged_without_transmission() -> None:
    radio = MockRadio()
    provider = MockProvider(error=ComedyProviderError("API unavailable"))
    bot = make_bot(radio=radio, provider=provider)
    await bot.on_channel_message(
        {
            "channel_idx": 3,
            "text": "Smoke (WB7WRW): Hello",
            "sender_timestamp": 108,
        }
    )

    await bot.start()
    await bot.queue.join()
    await bot.stop()
    assert radio.sent == []


@pytest.mark.asyncio
async def test_ace_character_prefix_is_used_in_loop_prevention() -> None:
    bot = make_bot()
    await bot.on_channel_message(
        {
            "channel_idx": 3,
            "sender_name": "Someone",
            "text": "Ace: We are a bot.",
            "sender_timestamp": 109,
        }
    )
    assert bot.queue.empty()


@pytest.mark.asyncio
async def test_startup_refuses_missing_reddwarffans_channel(tmp_path) -> None:
    class MissingChannelRadio:
        def __init__(self) -> None:
            self.is_connected = True
            self.subscriptions = []

        async def connect(self) -> None:
            return None

        async def refresh_device_info(self):
            return {"radio_name": "RedDwarfFans"}

        async def list_channels(self):
            return [{"index": 0, "name": "Public"}]

        def subscribe_channel_messages(self, callback) -> None:
            self.subscriptions.append(callback)

        async def start_auto_message_fetching(self) -> None:
            return None

        async def disconnect(self) -> None:
            self.is_connected = False

    radio = MissingChannelRadio()

    def radio_factory(**kwargs):
        return radio

    def provider_factory(project_root):
        return MockProvider()

    exit_code = await async_main(
        radio_factory=radio_factory,
        provider_factory=provider_factory,
    )
    assert exit_code == 1
    assert radio.subscriptions == []
