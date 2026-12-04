from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

from radio.meshcore_radio import (
    MeshCoreRadio,
    MeshCoreRadioError,
    list_serial_ports,
)


PROJECT_ROOT = Path(__file__).resolve().parent


def load_radio_config() -> dict:
    with (PROJECT_ROOT / "config.yaml").open("r", encoding="utf-8") as config_file:
        config = yaml.safe_load(config_file) or {}
    radio_config = config.get("radio", {})
    return radio_config.get("meshcore", {})


def print_help() -> None:
    print("Commands:")
    print("  /ports             List available serial ports")
    print("  /connect [port]    Connect to a port or the configured port")
    print("  /disconnect        Disconnect cleanly")
    print("  /info              Display radio name, model and firmware")
    print("  /channels          List configured channels")
    print("  /contacts          List direct-message contacts")
    print("  /sendchan <index> <message>")
    print("  /senddm <name-or-prefix> <message>")
    print("  /setname <name>  Set the advertised node name")
    print("  /joinhash <#channel>  Add a hashtag channel")
    print("  /radioinfo         Display RF and transmit settings")
    print("  /setradio <frequency> <bandwidth> <sf> <cr>")
    print("  /debugchannels     Display sanitized raw channel slot responses")
    print("  /help              Display commands")
    print("  /exit              Exit")


async def print_channel_message(payload: dict) -> None:
    timestamp = format_incoming_timestamp(payload)
    sender = (
        payload.get("sender")
        or payload.get("sender_name")
        or payload.get("pubkey_prefix")
        or "Unknown"
    )
    print(
        f"[channel {payload.get('channel_idx', payload.get('channel_index', '?'))}] "
        f"{timestamp} {sender}: {sanitize_console_text(payload.get('text', ''))}"
    )
    metadata = {
        key: value
        for key, value in payload.items()
        if key not in {
            "text", "channel_idx", "channel_index", "sender", "sender_name",
            "sender_timestamp", "recv_time",
        }
    }
    if metadata:
        print(f"  metadata: {metadata}")


async def print_direct_message(payload: dict) -> None:
    timestamp = format_incoming_timestamp(payload)
    sender = (
        payload.get("sender")
        or payload.get("sender_name")
        or payload.get("pubkey_prefix")
        or "Unknown"
    )
    print(f"[direct] {timestamp} {sender}: {sanitize_console_text(payload.get('text', ''))}")
    metadata = {
        key: value
        for key, value in payload.items()
        if key not in {
            "text", "sender", "sender_name", "pubkey_prefix",
            "sender_timestamp", "recv_time",
        }
    }
    if metadata:
        print(f"  metadata: {metadata}")


def sanitize_console_text(value: object) -> str:
    text = str(value or "")
    return "".join(character if character.isprintable() else "?" for character in text)


def format_incoming_timestamp(payload: dict) -> str:
    raw = payload.get("sender_timestamp")
    if raw is None:
        raw = payload.get("recv_time")
    try:
        timestamp = float(raw)
        if timestamp <= 0:
            return "timestamp=unknown"
        return datetime.fromtimestamp(timestamp, tz=timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
    except (TypeError, ValueError, OverflowError):
        return "timestamp=unknown"


async def read_console_line(prompt: str) -> str:
    return await asyncio.to_thread(input, prompt)


async def confirm(message: str) -> bool:
    answer = await read_console_line(f"{message} Type yes to confirm: ")
    answer = answer.strip().lower()
    return answer == "yes"


async def async_main(port: str | None) -> int:
    meshcore_config = load_radio_config()
    radio = MeshCoreRadio(
        serial_port=port,
        baud_rate=int(meshcore_config.get("baud_rate", 115200)),
        debug=bool(meshcore_config.get("debug", False)),
        project_root=PROJECT_ROOT,
    )
    print("RedDwarfFans MeshCore Radio Test")
    print("Manual transmission only; no messages are sent automatically.")

    while True:
        try:
            line = (await read_console_line("\nRadio> ")).strip()
        except (EOFError, KeyboardInterrupt):
            if radio.is_connected:
                await radio.disconnect()
            print("\nGoodbye.")
            return 0

        if not line:
            continue
        if line == "/exit":
            if radio.is_connected:
                await radio.disconnect()
            print("Goodbye.")
            return 0
        if line == "/help":
            print_help()
            continue
        if line == "/ports":
            ports = list_serial_ports()
            if not ports:
                print("No serial ports found.")
            for port_info in ports:
                print(
                    f"{port_info.device} - {port_info.description} "
                    f"[{port_info.hardware_id}]"
                )
            continue
        if line == "/connect" or line.startswith("/connect "):
            parts = line.split(maxsplit=1)
            if len(parts) == 2:
                try:
                    radio.set_serial_port(parts[1])
                except MeshCoreRadioError as error:
                    print(f"Connection error: {error}")
                    continue
            try:
                if radio.is_connected:
                    await radio.disconnect()
                await radio.connect()
                radio.subscribe_channel_messages(print_channel_message)
                radio.subscribe_direct_messages(print_direct_message)
                await radio.start_auto_message_fetching()
                print(f"Connected to {radio.serial_port}.")
            except MeshCoreRadioError as error:
                print(f"Connection error: {error}")
            continue
        if line == "/disconnect":
            try:
                await radio.disconnect()
                print("Disconnected.")
            except MeshCoreRadioError as error:
                print(f"Disconnection error: {error}")
            continue
        if line == "/info":
            try:
                info = await radio.refresh_device_info()
                print(
                    f"Radio: {info['radio_name']} "
                    f"model={info['model']} firmware={info['firmware']}"
                )
            except MeshCoreRadioError as error:
                print(f"Radio error: {error}")
            continue
        if line == "/channels":
            try:
                channels = await radio.list_channels()
                if not channels:
                    print("No configured channels returned.")
                for channel in channels:
                    print(f"{channel['index']}: {channel['name']}")
            except MeshCoreRadioError as error:
                print(f"Radio error: {error}")
            continue
        if line == "/debugchannels":
            try:
                diagnostics = await radio.debug_channels()
                print(f"Supported channel slots: {radio.max_channels}")
                for diagnostic in diagnostics:
                    print(
                        f"slot={diagnostic['slot']} "
                        f"type={diagnostic['response_type']} "
                        f"is_error={diagnostic['is_error']} "
                        f"payload={diagnostic['payload']}"
                    )
            except MeshCoreRadioError as error:
                print(f"Channel debug error: {error}")
            continue
        if line == "/contacts":
            try:
                contacts = await radio.list_contacts()
                if not contacts:
                    print("No contacts returned.")
                for contact in contacts:
                    print(
                        f"{contact['name']} "
                        f"[{contact['public_key_prefix'] or 'unknown prefix'}]"
                    )
            except MeshCoreRadioError as error:
                print(f"Radio error: {error}")
            continue
        if line.startswith("/setname "):
            name = line[len("/setname ") :].strip()
            if not name:
                print("Usage: /setname <name>")
                continue
            try:
                current = await radio.get_radio_info()
                confirmed = True
                if current["radio_name"] not in {"Unknown", name}:
                    confirmed = await confirm(
                        f"Replace radio name {current['radio_name']!r} with {name!r}?"
                    )
                    if not confirmed:
                        print("Radio name change cancelled.")
                        continue
                verified = await radio.set_node_name(name, confirmed=confirmed)
                print(f"Verified radio name: {verified['radio_name']}")
            except MeshCoreRadioError as error:
                print(f"Radio error: {error}")
            continue
        if line.startswith("/joinhash "):
            channel_name = line[len("/joinhash ") :].strip()
            if not channel_name:
                print("Usage: /joinhash <channel_name>")
                continue
            try:
                existing = await radio.list_channels()
                if any(channel["name"] == channel_name for channel in existing):
                    print(f"Channel already configured: {channel_name}")
                    continue
                available_slot = next(
                    (
                        index
                        for index in range(radio.max_channels)
                        if not any(channel["index"] == index for channel in existing)
                    ),
                    None,
                )
                if available_slot is None:
                    print("No available channel slot; no channel was overwritten.")
                    continue
                verified = await radio.join_hash_channel(
                    channel_name, confirmed=True
                )
                print(
                    f"Verified channel {verified['index']}: {verified['name']}"
                )
            except MeshCoreRadioError as error:
                print(f"Channel error: {error}")
            continue
        if line == "/radioinfo":
            try:
                info = await radio.get_radio_info()
                print(
                    f"Frequency: {info['frequency']} MHz\n"
                    f"Bandwidth: {info['bandwidth']} kHz\n"
                    f"Spreading factor: {info['spreading_factor']}\n"
                    f"Coding rate: {info['coding_rate']}\n"
                    f"Transmit power: {info['tx_power']} dBm"
                )
            except MeshCoreRadioError as error:
                print(f"Radio error: {error}")
            continue
        if line.startswith("/setradio "):
            parts = line.split()
            if len(parts) != 5:
                print(
                    "Usage: /setradio <frequency> <bandwidth> "
                    "<spreading_factor> <coding_rate>"
                )
                continue
            try:
                frequency = float(parts[1])
                bandwidth = float(parts[2])
                spreading_factor = int(parts[3])
                coding_rate = int(parts[4])
                current = await radio.get_radio_info()
                differs = (
                    current["frequency"] is not None
                    and (
                        float(current["frequency"]) != frequency
                        or float(current["bandwidth"]) != bandwidth
                        or int(current["spreading_factor"]) != spreading_factor
                        or int(current["coding_rate"]) != coding_rate
                    )
                )
                if differs:
                    if not await confirm(
                        "Replace the existing RF frequency, bandwidth, spreading "
                        "factor and coding rate?"
                    ):
                        print("Radio setting change cancelled.")
                        continue
                verified = await radio.set_radio_settings(
                    frequency,
                    bandwidth,
                    spreading_factor,
                    coding_rate,
                    confirmed=True,
                )
                print(
                    f"Verified: {verified['frequency']} MHz, "
                    f"{verified['bandwidth']} kHz, SF{verified['spreading_factor']}, "
                    f"CR{verified['coding_rate']}"
                )
            except (MeshCoreRadioError, ValueError) as error:
                print(f"Radio error: {error}")
            continue
        if line.startswith("/sendchan "):
            parts = line.split(" ", 2)
            if len(parts) != 3:
                print("Usage: /sendchan <index> <message>")
                continue
            try:
                channel_index = int(parts[1])
                await radio.send_channel_message(channel_index, parts[2])
                print("Channel message sent.")
            except (MeshCoreRadioError, ValueError) as error:
                print(f"Send error: {error}")
            continue
        if line.startswith("/senddm "):
            parts = line.split(" ", 2)
            if len(parts) != 3:
                print("Usage: /senddm <name-or-prefix> <message>")
                continue
            try:
                await radio.send_direct_message(parts[1], parts[2])
                print("Direct message sent.")
            except MeshCoreRadioError as error:
                print(f"Send error: {error}")
            continue

        print("Unknown command. Use /help.")


def main() -> int:
    parser = argparse.ArgumentParser(description="RedDwarfFans MeshCore radio test")
    parser.add_argument(
        "--port",
        help="Windows COM port or Linux serial device",
    )
    args = parser.parse_args()
    return asyncio.run(async_main(args.port))


if __name__ == "__main__":
    sys.exit(main())
