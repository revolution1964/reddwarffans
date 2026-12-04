from __future__ import annotations

import asyncio
import pytest

from providers.openai_provider import ComedyProviderError
from run_bot import EchoTracker, RedDwarfBot, async_main


class MockRadio:
    def __init__(self) -> None:
        self.sent = []
        self.is_connected = True
        self.echo_callback = None

    async def send_channel_message(
        self,
        channel_index: int,
        message: str,
        timestamp: int | None = None,
    ):
        self.sent.append((channel_index, message, timestamp))
        if self.echo_callback:
            await self.echo_callback(channel_index, message, timestamp)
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
    channel_retry_enabled=False,
    channel_heard_timeout=0.02,
    channel_max_retries=2,
    retry_delay_rng=lambda: 0.01,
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
        channel_retry_enabled=channel_retry_enabled,
        channel_heard_timeout=channel_heard_timeout,
        channel_max_retries=channel_max_retries,
        channel_retry_delay_min=0,
        channel_retry_delay_max=0.02,
        retry_delay_rng=retry_delay_rng,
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
async def test_successful_first_transmission_has_no_retry() -> None:
    radio = MockRadio()
    bot = make_bot(
        radio=radio,
        channel_retry_enabled=True,
        channel_heard_timeout=0.05,
        channel_max_retries=2,
        retry_delay_rng=lambda: 0.01,
    )

    async def echo_callback(channel_index, message, timestamp):
        await bot.on_rx_log(
            {
                "chan_name": "#reddwarffans",
                "channel_idx": channel_index,
                "message": message,
                "sender_timestamp": timestamp,
                "pkt_hash": "packet-1",
                "path_len": 1,
            }
        )

    radio.echo_callback = echo_callback
    confirmed = await bot._send_character_with_retries(
        "Kryten",
        "Kryten: Sir.",
        12,
    )
    assert confirmed is True
    assert len(radio.sent) == 1


@pytest.mark.asyncio
async def test_successful_second_transmission_retries_once() -> None:
    radio = MockRadio()
    bot = make_bot(
        radio=radio,
        channel_retry_enabled=True,
        channel_heard_timeout=0.01,
        channel_max_retries=2,
        retry_delay_rng=lambda: 0.001,
    )
    send_count = 0

    async def echo_callback(channel_index, message, timestamp):
        nonlocal send_count
        send_count += 1
        if send_count == 2:
            await bot.on_rx_log(
                {
                    "chan_name": "#reddwarffans",
                    "message": message,
                    "sender_timestamp": timestamp,
                    "pkt_hash": "packet-2",
                    "path_len": 1,
                }
            )

    radio.echo_callback = echo_callback
    confirmed = await bot._send_character_with_retries(
        "Lister",
        "Lister: Again.",
        14,
    )
    assert confirmed is True
    assert len(radio.sent) == 2


@pytest.mark.asyncio
async def test_exhausted_retries_stop_after_three_attempts() -> None:
    radio = MockRadio()
    bot = make_bot(
        radio=radio,
        channel_retry_enabled=True,
        channel_heard_timeout=0.001,
        channel_max_retries=2,
        retry_delay_rng=lambda: 0.001,
    )
    confirmed = await bot._send_character_with_retries(
        "Holly",
        "Holly: Nothing.",
        15,
    )
    assert confirmed is False
    assert len(radio.sent) == 3


@pytest.mark.asyncio
async def test_late_echo_cancels_scheduled_retry() -> None:
    radio = MockRadio()
    bot = make_bot(
        radio=radio,
        channel_retry_enabled=True,
        channel_heard_timeout=0.01,
        channel_max_retries=2,
        retry_delay_rng=lambda: 0.05,
    )

    async def late_echo() -> None:
        await asyncio.sleep(0.015)
        tracker = bot._active_echo_tracker
        if tracker is not None:
            await bot.on_rx_log(
                {
                    "chan_name": "#reddwarffans",
                    "message": "Cat: Wait.",
                    "sender_timestamp": next(iter(tracker.timestamps)),
                    "pkt_hash": "late-packet",
                    "path_len": 1,
                }
            )

    task = asyncio.create_task(late_echo())
    confirmed = await bot._send_character_with_retries(
        "Cat",
        "Cat: Wait.",
        12,
    )
    await task
    assert confirmed is True
    assert len(radio.sent) == 1


@pytest.mark.asyncio
async def test_unrelated_packet_does_not_confirm_echo() -> None:
    radio = MockRadio()
    bot = make_bot(
        radio=radio,
        channel_retry_enabled=True,
        channel_heard_timeout=0.001,
        channel_max_retries=0,
    )

    await bot.on_rx_log(
        {
            "chan_name": "#reddwarffans",
            "message": "Lister: Different.",
            "sender_timestamp": 999,
            "pkt_hash": "unrelated",
            "path_len": 1,
        }
    )
    confirmed = await bot._send_character_with_retries(
        "Ace",
        "Ace: Requested.",
        14,
    )
    assert confirmed is False
    assert len(radio.sent) == 1


@pytest.mark.asyncio
async def test_duplicate_echoes_count_once() -> None:
    radio = MockRadio()
    bot = make_bot(
        radio=radio,
        channel_retry_enabled=True,
        channel_heard_timeout=0.05,
        channel_max_retries=1,
    )

    async def duplicate_echo_callback(channel_index, message, timestamp):
        payload = {
            "chan_name": "#reddwarffans",
            "message": message,
            "sender_timestamp": timestamp,
            "pkt_hash": "same-packet",
            "path_len": 1,
        }
        await bot.on_rx_log(payload)
        await bot.on_rx_log(payload)

    radio.echo_callback = duplicate_echo_callback
    confirmed = await bot._send_character_with_retries(
        "Rimmer",
        "Rimmer: One.",
        13,
    )
    assert confirmed is True
    assert bot._active_echo_tracker is None
    assert len(radio.sent) == 1


@pytest.mark.asyncio
async def test_local_origin_packet_with_zero_path_is_not_a_repeater_echo() -> None:
    radio = MockRadio()
    bot = make_bot(
        radio=radio,
        channel_retry_enabled=True,
        channel_heard_timeout=0.001,
        channel_max_retries=0,
    )
    loop = asyncio.get_running_loop()
    bot._active_echo_tracker = EchoTracker(
        character="Kryten",
        channel_index=3,
        channel_name="#reddwarffans",
        message="Kryten: Test.",
        timestamps={500},
        packet_ids=set(),
        future=loop.create_future(),
    )
    await bot.on_rx_log(
        {
            "chan_name": "#reddwarffans",
            "message": "Kryten: Test.",
            "sender_timestamp": 500,
            "pkt_hash": "local-origin",
            "path_len": 0,
        }
    )
    assert bot._active_echo_tracker.future.done() is False


@pytest.mark.asyncio
async def test_same_packet_via_different_paths_counts_as_two_repeats() -> None:
    radio = MockRadio()
    bot = make_bot(
        radio=radio,
        channel_retry_enabled=True,
        channel_heard_timeout=0.05,
        channel_max_retries=1,
    )
    loop = asyncio.get_running_loop()
    bot._active_echo_tracker = EchoTracker(
        character="Lister",
        channel_index=3,
        channel_name="#reddwarffans",
        message="Lister: Test.",
        timestamps={501},
        packet_ids=set(),
        future=loop.create_future(),
    )
    base = {
        "chan_name": "#reddwarffans",
        "message": "Lister: Test.",
        "sender_timestamp": 501,
        "pkt_hash": "shared-packet",
        "path_len": 1,
    }
    await bot.on_rx_log({**base, "path": "aa"})
    await bot.on_rx_log({**base, "path": "bb"})
    assert bot._active_echo_tracker.heard_count == 2


@pytest.mark.asyncio
async def test_multiple_character_replies_wait_for_retries_in_order() -> None:
    radio = MockRadio()
    bot = make_bot(
        radio=radio,
        channel_retry_enabled=True,
        channel_heard_timeout=0.001,
        channel_max_retries=1,
        retry_delay_rng=lambda: 0.001,
    )
    send_count_by_message = {}

    async def ordered_echo_callback(channel_index, message, timestamp):
        send_count_by_message[message] = send_count_by_message.get(message, 0) + 1
        if message.startswith("Lister:") and send_count_by_message[message] == 2:
            await bot.on_rx_log(
                {
                    "chan_name": "#reddwarffans",
                    "message": message,
                    "sender_timestamp": timestamp,
                    "pkt_hash": "lister-retry",
                    "path_len": 1,
                }
            )
        if message.startswith("Rimmer:"):
            await bot.on_rx_log(
                {
                    "chan_name": "#reddwarffans",
                    "message": message,
                    "sender_timestamp": timestamp,
                    "pkt_hash": "rimmer-first",
                    "path_len": 1,
                }
            )

    radio.echo_callback = ordered_echo_callback
    first = await bot._send_character_with_retries(
        "Lister",
        "Lister: First.",
        13,
    )
    second = await bot._send_character_with_retries(
        "Rimmer",
        "Rimmer: Second.",
        15,
    )
    assert first is True
    assert second is True
    assert [item[1] for item in radio.sent[:2]] == [
        "Lister: First.",
        "Lister: First.",
    ]
    assert radio.sent[2][1] == "Rimmer: Second."


@pytest.mark.asyncio
async def test_incoming_message_processed_while_retry_waiting() -> None:
    radio = MockRadio()
    bot = make_bot(
        radio=radio,
        channel_retry_enabled=True,
        channel_heard_timeout=0.001,
        channel_max_retries=1,
        retry_delay_rng=lambda: 0.001,
    )
    incoming_task = asyncio.create_task(
        bot.on_channel_message(
            {
                "channel_idx": 3,
                "text": "Operator: Still here",
                "sender_timestamp": 300,
            }
        )
    )
    await bot._send_character_with_retries(
        "Kryten",
        "Kryten: Waiting.",
        16,
    )
    await incoming_task
    assert bot.queue.qsize() == 1


@pytest.mark.asyncio
async def test_retry_feature_disabled_sends_once() -> None:
    radio = MockRadio()
    bot = make_bot(
        radio=radio,
        channel_retry_enabled=False,
        channel_max_retries=2,
    )
    confirmed = await bot._send_character_with_retries(
        "Ace",
        "Ace: Disabled.",
        14,
    )
    assert confirmed is True
    assert len(radio.sent) == 1


@pytest.mark.asyncio
async def test_retries_do_not_generate_additional_comedy_requests() -> None:
    radio = MockRadio()
    provider = MockProvider([{"character": "Lister", "message": "One."}])
    bot = make_bot(
        radio=radio,
        provider=provider,
        channel_retry_enabled=True,
        channel_heard_timeout=0.001,
        channel_max_retries=2,
        retry_delay_rng=lambda: 0.001,
    )
    await bot.on_channel_message(
        {
            "channel_idx": 3,
            "text": "Operator: Hello",
            "sender_timestamp": 400,
        }
    )
    await bot.start()
    await bot.queue.join()
    await bot.stop()
    assert provider.generated == ["Operator: Hello"]
    assert len(radio.sent) == 3


@pytest.mark.asyncio
async def test_disconnect_cancels_active_echo_tracker() -> None:
    radio = MockRadio()
    bot = make_bot(
        radio=radio,
        channel_retry_enabled=True,
    )
    loop = asyncio.get_running_loop()
    bot._active_echo_tracker = EchoTracker(
        character="Ace",
        channel_index=3,
        channel_name="#reddwarffans",
        message="Ace: Still.",
        timestamps={100},
        packet_ids=set(),
        future=loop.create_future(),
    )
    await bot.stop()
    assert bot._active_echo_tracker is None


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
        (3, "Lister: First.", None),
        (3, "Rimmer: Second.", None),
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
