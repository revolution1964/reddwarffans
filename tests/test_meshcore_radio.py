from __future__ import annotations

from types import SimpleNamespace
import hashlib

import pytest

from radio.meshcore_radio import (
    MeshCoreRadio,
    MeshCoreRadioError,
    SerialPortInfo,
)


class MockCommands:
    def __init__(self) -> None:
        self.sent_channel = None
        self.sent_direct = None
        self.node_name = "RedDwarfTest"
        self.radio_settings = {
            "radio_freq": 869.525,
            "radio_bw": 250.0,
            "radio_sf": 10,
            "radio_cr": 5,
            "tx_power": 20,
        }
        self.channels = {
            0: {
                "channel_idx": 0,
                "channel_name": "Public",
                "channel_secret": b"\x00" * 16,
                "channel_hash": "00",
            }
        }
        self.max_channels = 8
        self.communication_error_slot = None

    async def send_device_query(self):
        return SimpleNamespace(
            type="device_info",
            payload={
                "model": "Heltec V3",
                "firmware": "1.2.3",
                "ver": "1.2.3",
                "fw_build": "test",
                "max_channels": 8,
            },
        )

    async def send_appstart(self):
        return SimpleNamespace(
            type="self_info",
            payload={"adv_name": self.node_name, "name": self.node_name, **self.radio_settings},
        )

    async def get_channel(self, index: int):
        if self.communication_error_slot == index:
            return SimpleNamespace(
                type="command_error",
                payload={"reason": "timeout", "error_code": 1},
            )
        if index in self.channels:
            return SimpleNamespace(
                type="channel_info",
                payload=self.channels[index],
            )
        return SimpleNamespace(
            type="channel_info",
            payload={
                "channel_idx": index,
                "channel_name": "",
                "channel_secret": b"\x00" * 16,
                "channel_hash": "00",
            },
        )

    async def set_name(self, name: str):
        self.node_name = name
        return SimpleNamespace(type="ok", payload={"success": True})

    async def set_radio(self, freq: float, bw: float, sf: int, cr: int):
        self.radio_settings.update(
            {
                "radio_freq": freq,
                "radio_bw": bw,
                "radio_sf": sf,
                "radio_cr": cr,
            }
        )
        return SimpleNamespace(type="ok", payload={"success": True})

    async def set_channel(self, channel_index: int, channel_name: str, secret: bytes):
        assert len(secret) == 16
        self.channels[channel_index] = {
            "channel_idx": channel_index,
            "channel_name": channel_name,
            "channel_secret": secret,
            "channel_hash": hashlib.sha256(secret).hexdigest()[:2],
        }
        return SimpleNamespace(type="ok", payload={"success": True})

    async def get_contacts(self):
        return SimpleNamespace(
            type="contacts",
            payload={
                "aa" * 32: {
                    "adv_name": "Bob",
                    "public_key": "aa" * 32,
                }
            },
        )

    async def send_chan_msg(
        self,
        channel_index: int,
        message: str,
        timestamp: int | None = None,
    ):
        self.sent_channel = (channel_index, message, timestamp)
        return SimpleNamespace(type="message_sent", payload={"sent": True})

    async def send_msg(self, destination, message: str):
        self.sent_direct = (destination, message)
        return SimpleNamespace(type="message_sent", payload={"sent": True})


class MockMeshCore:
    def __init__(self) -> None:
        self.commands = MockCommands()
        self.is_connected = True
        self.disconnect_called = False
        self.subscriptions = []
        self.auto_fetch_started = False
        self.channel_logs_decrypted = False

    def set_decrypt_channel_logs(self, enabled: bool) -> None:
        self.channel_logs_decrypted = enabled

    async def disconnect(self) -> None:
        self.disconnect_called = True
        self.is_connected = False

    def subscribe(self, event_type, callback):
        subscription = (event_type, callback)
        self.subscriptions.append(subscription)
        return subscription

    def unsubscribe(self, subscription) -> None:
        if subscription in self.subscriptions:
            self.subscriptions.remove(subscription)

    async def start_auto_message_fetching(self):
        self.auto_fetch_started = True
        return (None, None)

    async def stop_auto_message_fetching(self):
        self.auto_fetch_started = False


@pytest.fixture
def radio(tmp_path) -> MeshCoreRadio:
    (tmp_path / "config.yaml").write_text(
        "radio:\n"
        "  meshcore:\n"
        "    serial_port: COM9\n"
        "    baud_rate: 115200\n"
        "    debug: false\n",
        encoding="utf-8",
    )
    mock_meshcore = MockMeshCore()

    async def mock_factory(port, baudrate, debug=False, rts=None, dtr=None):
        assert port == "COM9"
        assert baudrate == 115200
        return mock_meshcore

    instance = MeshCoreRadio(project_root=tmp_path, meshcore_factory=mock_factory)
    instance._mock_meshcore = mock_meshcore
    return instance


def test_serial_port_info_values() -> None:
    port = SerialPortInfo("COM3", "USB Serial", "USB VID:PID=1234")
    assert port.device == "COM3"
    assert port.description == "USB Serial"


def test_set_serial_port_normalizes_windows_com_name(radio: MeshCoreRadio) -> None:
    radio.set_serial_port("com3")
    assert radio.serial_port == "COM3"


def test_set_serial_port_rejects_empty_value(radio: MeshCoreRadio) -> None:
    with pytest.raises(MeshCoreRadioError, match="cannot be empty"):
        radio.set_serial_port("   ")


@pytest.mark.asyncio
async def test_set_node_name_requires_confirmation(radio: MeshCoreRadio) -> None:
    await radio.connect()
    with pytest.raises(MeshCoreRadioError, match="Confirmation required"):
        await radio.set_node_name("RedDwarf")


@pytest.mark.asyncio
async def test_set_node_name_reads_back(radio: MeshCoreRadio) -> None:
    await radio.connect()
    verified = await radio.set_node_name("RedDwarf", confirmed=True)
    assert verified["radio_name"] == "RedDwarf"


@pytest.mark.asyncio
async def test_join_hash_channel_uses_exact_sha256_prefix(
    radio: MeshCoreRadio,
) -> None:
    await radio.connect()
    channel = await radio.join_hash_channel("#RedDwarfFans", confirmed=True)
    assert channel == {"index": 1, "name": "#RedDwarfFans"}
    secret = hashlib.sha256("#RedDwarfFans".encode("utf-8")).digest()[:16]
    assert len(secret) == 16
    assert radio._mock_meshcore.commands.channels[1]["channel_name"] == "#RedDwarfFans"


@pytest.mark.asyncio
async def test_join_hash_channel_does_not_overwrite(
    radio: MeshCoreRadio,
) -> None:
    await radio.connect()
    first = await radio.join_hash_channel("#RedDwarfFans", confirmed=True)
    first_secret = hashlib.sha256("#RedDwarfFans".encode("utf-8")).digest()[:16]
    second = await radio.join_hash_channel("#RedDwarfFans", confirmed=True)
    assert first["name"] == "#RedDwarfFans"
    assert second["name"] == "#RedDwarfFans"
    assert radio._mock_meshcore.commands.channels[0]["channel_name"] == "Public"
    assert len(first_secret) == 16


@pytest.mark.asyncio
async def test_radio_info_and_set_radio_read_back(
    radio: MeshCoreRadio,
) -> None:
    await radio.connect()
    info = await radio.get_radio_info()
    assert info["frequency"] == 869.525
    assert info["tx_power"] == 20

    verified = await radio.set_radio_settings(
        915.0,
        250.0,
        10,
        5,
        confirmed=True,
    )
    assert verified["frequency"] == 915.0


@pytest.mark.asyncio
async def test_connect_reads_device_information(radio: MeshCoreRadio) -> None:
    await radio.connect()
    assert radio._mock_meshcore.channel_logs_decrypted is True
    info = await radio.refresh_device_info()
    assert info == {
        "radio_name": "RedDwarfTest",
        "model": "Heltec V3",
        "firmware": "1.2.3",
        "max_channels": 8,
    }


@pytest.mark.asyncio
async def test_disconnect_cleans_up(radio: MeshCoreRadio) -> None:
    await radio.connect()
    mock_meshcore = radio._mock_meshcore
    await radio.start_auto_message_fetching()
    await radio.disconnect()
    assert mock_meshcore.disconnect_called is True
    assert mock_meshcore.auto_fetch_started is False
    assert radio.is_connected is False


@pytest.mark.asyncio
async def test_list_channels(radio: MeshCoreRadio) -> None:
    await radio.connect()
    channels = await radio.list_channels()
    assert channels == [{"index": 0, "name": "Public"}]


@pytest.mark.asyncio
async def test_debug_channels_redacts_channel_secret(radio: MeshCoreRadio) -> None:
    await radio.connect()
    diagnostics = await radio.debug_channels()
    assert diagnostics[0]["slot"] == 0
    assert diagnostics[0]["payload"]["channel_name"] == "Public"
    assert diagnostics[0]["payload"]["channel_secret"] == "<redacted>"
    assert diagnostics[1]["payload"]["channel_name"] == ""


@pytest.mark.asyncio
async def test_channel_communication_error_is_not_empty_slot(
    radio: MeshCoreRadio,
) -> None:
    await radio.connect()
    radio._mock_meshcore.commands.communication_error_slot = 2
    with pytest.raises(MeshCoreRadioError, match="channel slot 2"):
        await radio.list_channels()


@pytest.mark.asyncio
async def test_device_max_channels_limits_channel_reads(
    radio: MeshCoreRadio,
) -> None:
    await radio.connect()
    radio._mock_meshcore.commands.max_channels = 4
    radio.max_channels = 4
    diagnostics = await radio.debug_channels()
    assert len(diagnostics) == 4


@pytest.mark.asyncio
async def test_manual_channel_send(radio: MeshCoreRadio) -> None:
    await radio.connect()
    await radio.send_channel_message(0, "Hello")
    assert radio._mock_meshcore.commands.sent_channel == (0, "Hello", None)


@pytest.mark.asyncio
async def test_manual_channel_send_with_retry_timestamp(radio: MeshCoreRadio) -> None:
    await radio.connect()
    await radio.send_channel_message(0, "Hello", timestamp=1700000000)
    assert radio._mock_meshcore.commands.sent_channel == (
        0,
        "Hello",
        1700000000,
    )


@pytest.mark.asyncio
async def test_manual_direct_send_by_name(radio: MeshCoreRadio) -> None:
    await radio.connect()
    await radio.send_direct_message("Bob", "Hello Bob")
    destination, message = radio._mock_meshcore.commands.sent_direct
    assert destination["adv_name"] == "Bob"
    assert message == "Hello Bob"


@pytest.mark.asyncio
async def test_private_metadata_is_removed(radio: MeshCoreRadio) -> None:
    await radio.connect()
    safe = radio._safe_metadata(
        {
            "text": "Hello",
            "sender_name": "Bob",
            "public_key": "private-value",
            "channel_secret": "private-value",
        }
    )
    assert safe == {"text": "Hello", "sender_name": "Bob"}


@pytest.mark.asyncio
async def test_channel_and_direct_subscriptions_receive_events(
    radio: MeshCoreRadio,
) -> None:
    await radio.connect()
    received = []

    radio.subscribe_channel_messages(received.append)
    radio.subscribe_direct_messages(received.append)

    channel_subscription = radio._mock_meshcore.subscriptions[0]
    direct_subscription = radio._mock_meshcore.subscriptions[1]
    channel_subscription[1](
        SimpleNamespace(
            type="channel_message",
            payload={
                "channel_idx": 3,
                "sender_timestamp": 1700000000,
                "text": "Hello channel",
                "public_key": "must-not-leak",
            },
        )
    )
    direct_subscription[1](
        SimpleNamespace(
            type="contact_message",
            payload={
                "pubkey_prefix": "aabbcc",
                "sender_timestamp": 1700000001,
                "text": "Hello direct",
            },
        )
    )

    assert received == [
        {
            "channel_idx": 3,
            "sender_timestamp": 1700000000,
            "text": "Hello channel",
        },
        {
            "pubkey_prefix": "aabbcc",
            "sender_timestamp": 1700000001,
            "text": "Hello direct",
        },
    ]


@pytest.mark.asyncio
async def test_auto_message_fetching_starts_and_stops(radio: MeshCoreRadio) -> None:
    await radio.connect()
    mock_meshcore = radio._mock_meshcore

    await radio.start_auto_message_fetching()
    assert mock_meshcore.auto_fetch_started is True

    await radio.disconnect()
    assert mock_meshcore.auto_fetch_started is False


@pytest.mark.asyncio
async def test_send_requires_connection(radio: MeshCoreRadio) -> None:
    with pytest.raises(MeshCoreRadioError, match="not connected"):
        await radio.send_channel_message(0, "Hello")
