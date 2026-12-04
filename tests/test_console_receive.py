from __future__ import annotations

import asyncio
import builtins
import threading

import pytest

import test_radio


@pytest.mark.asyncio
async def test_incoming_event_is_processed_while_console_input_waits(
    monkeypatch,
) -> None:
    input_entered = threading.Event()

    def blocking_input(prompt: str) -> str:
        input_entered.wait(timeout=1)
        return "/exit"

    monkeypatch.setattr(builtins, "input", blocking_input)

    console_task = asyncio.create_task(test_radio.read_console_line("\nRadio> "))
    await asyncio.sleep(0.05)
    incoming_received = asyncio.Event()

    async def on_incoming(payload: dict) -> None:
        assert payload["text"] == "Hello from the radio"
        incoming_received.set()

    incoming_task = asyncio.create_task(on_incoming({"text": "Hello from the radio"}))
    await asyncio.wait_for(incoming_received.wait(), timeout=0.5)
    await incoming_task

    input_entered.set()
    assert await console_task == "/exit"
