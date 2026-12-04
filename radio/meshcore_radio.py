from __future__ import annotations

import asyncio
import hashlib
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import yaml

try:
    from meshcore import EventType, MeshCore
except ImportError:
    EventType = None
    MeshCore = None

try:
    import serial.tools.list_ports as list_ports
except ImportError:
    list_ports = None


class MeshCoreRadioError(RuntimeError):
    pass


logger = logging.getLogger("reddwarffans.radio")


@dataclass(frozen=True)
class SerialPortInfo:
    device: str
    description: str
    hardware_id: str


def list_serial_ports() -> list[SerialPortInfo]:
    if list_ports is None:
        return []
    return [
        SerialPortInfo(
            device=port.device,
            description=getattr(port, "description", "") or "",
            hardware_id=getattr(port, "hwid", "") or "",
        )
        for port in list_ports.comports()
    ]


class MeshCoreRadio:
    def __init__(
        self,
        serial_port: str | None = None,
        baud_rate: int = 115200,
        debug: bool = False,
        project_root: Path | None = None,
        meshcore_factory: Callable[..., Any] | None = None,
    ) -> None:
        self.project_root = project_root or Path(__file__).resolve().parent.parent
        config = self._load_config()
        radio_config = config.get("radio", {})
        meshcore_config = radio_config.get("meshcore", {})

        self.serial_port = serial_port or meshcore_config.get("serial_port") or None
        self.baud_rate = baud_rate or int(meshcore_config.get("baud_rate", 115200))
        self.debug = debug or bool(meshcore_config.get("debug", False))
        self._meshcore_factory = meshcore_factory
        self.meshcore: Any | None = None
        self.channel_subscriptions: list[Any] = []
        self.rx_log_subscriptions: list[Any] = []
        self._callback_tasks: set[asyncio.Task[Any]] = set()
        self._auto_fetch_started = False
        self.max_channels = 8

    def _load_config(self) -> dict[str, Any]:
        config_path = self.project_root / "config.yaml"
        if not config_path.is_file():
            return {}
        with config_path.open("r", encoding="utf-8") as config_file:
            config = yaml.safe_load(config_file)
        return config if isinstance(config, dict) else {}

    @property
    def is_connected(self) -> bool:
        if self.meshcore is None:
            return False
        connection_status = getattr(self.meshcore, "is_connected", None)
        if callable(connection_status):
            connection_status = connection_status()
        if connection_status is not None:
            return bool(connection_status)
        return True

    def set_serial_port(self, serial_port: str) -> None:
        normalized = serial_port.strip()
        if not normalized:
            raise MeshCoreRadioError("Serial port cannot be empty.")
        if normalized.lower().startswith("com"):
            normalized = normalized.upper()
        self.serial_port = normalized

    async def connect(self) -> None:
        if not self.serial_port:
            raise MeshCoreRadioError(
                "No serial port configured. Use --port or set radio.meshcore.serial_port."
            )
        if MeshCore is None and self._meshcore_factory is None:
            raise MeshCoreRadioError(
                "The meshcore package is not installed."
            )

        factory = self._meshcore_factory or MeshCore.create_serial
        try:
            self.meshcore = await factory(
                self.serial_port,
                self.baud_rate,
                debug=self.debug,
            )
        except Exception as error:
            self.meshcore = None
            raise MeshCoreRadioError(
                f"Could not connect to {self.serial_port}: {error}"
            ) from error

        if self.meshcore is None:
            raise MeshCoreRadioError(
                f"Could not connect to {self.serial_port}: "
                "the radio did not respond."
            )
        if not self.is_connected:
            await self._safe_disconnect_after_failed_connect()
            raise MeshCoreRadioError(
                f"Could not connect to {self.serial_port}: "
                "the serial connection is not active."
            )

        await self.refresh_device_info()
        set_decrypt_channel_logs = getattr(
            self.meshcore,
            "set_decrypt_channel_logs",
            None,
        )
        if callable(set_decrypt_channel_logs):
            set_decrypt_channel_logs(True)

    async def _safe_disconnect_after_failed_connect(self) -> None:
        if self.meshcore is None:
            return
        try:
            await self.meshcore.disconnect()
        except Exception:
            pass
        finally:
            self.meshcore = None

    async def disconnect(self) -> None:
        if self.meshcore is None:
            await self._stop_auto_message_fetching()
            return
        await self._stop_auto_message_fetching()
        unsubscribe = getattr(self.meshcore, "unsubscribe", None)
        for subscription in self.channel_subscriptions:
            if callable(unsubscribe):
                unsubscribe(subscription)
        self.channel_subscriptions.clear()
        for subscription in self.rx_log_subscriptions:
            if callable(unsubscribe):
                unsubscribe(subscription)
        self.rx_log_subscriptions.clear()
        for task in tuple(self._callback_tasks):
            task.cancel()
        if self._callback_tasks:
            await asyncio.gather(*tuple(self._callback_tasks), return_exceptions=True)
        self._callback_tasks.clear()

        try:
            await self.meshcore.disconnect()
        except Exception as error:
            raise MeshCoreRadioError(f"Error disconnecting from the radio: {error}") from error
        finally:
            self.meshcore = None

    async def refresh_device_info(self) -> dict[str, Any]:
        if self.meshcore is None:
            raise MeshCoreRadioError("Radio is not connected.")
        try:
            device_result = await self.meshcore.commands.send_device_query()
            if self._is_error(device_result):
                raise MeshCoreRadioError(
                    f"Could not read radio device information: {device_result.payload}"
                )
            payload = getattr(device_result, "payload", {}) or {}
            if not isinstance(payload, dict):
                payload = {}

            self_info = await self.meshcore.commands.send_appstart()
            self_payload = (
                getattr(self_info, "payload", {}) or {}
                if not self._is_error(self_info)
                else {}
            )
            if not isinstance(self_payload, dict):
                self_payload = {}
            max_channels = int(payload.get("max_channels", self.max_channels))
            if max_channels < 1:
                max_channels = self.max_channels
            self.max_channels = max_channels

            return {
                "radio_name": self_payload.get("adv_name")
                or self_payload.get("name")
                or payload.get("name")
                or "Unknown",
                "model": payload.get("model") or "Unknown",
                "firmware": payload.get("firmware")
                or payload.get("fw_ver")
                or payload.get("version")
                or "Unknown",
                "max_channels": max_channels,
            }
        except MeshCoreRadioError:
            raise
        except Exception as error:
            raise MeshCoreRadioError(
                f"Could not query radio information: {error}"
            ) from error

    async def list_channels(self) -> list[dict[str, Any]]:
        if self.meshcore is None:
            raise MeshCoreRadioError("Radio is not connected.")

        channels: list[dict[str, Any]] = []
        try:
            for channel_index in range(self.max_channels):
                result = await self.meshcore.commands.get_channel(channel_index)
                if self._is_error(result):
                    payload = getattr(result, "payload", {}) or {}
                    raise MeshCoreRadioError(
                        f"Could not read channel slot {channel_index}: "
                        f"{payload if payload else 'communication error'}"
                    )
                payload = getattr(result, "payload", {}) or {}
                if not isinstance(payload, dict):
                    raise MeshCoreRadioError(
                        f"Channel slot {channel_index} returned an invalid response."
                    )

                name = payload.get("channel_name")
                if not name:
                    continue
                channels.append(
                    {
                        "index": payload.get("channel_idx", channel_index),
                        "name": name,
                    }
                )
        except MeshCoreRadioError:
            raise
        except Exception as error:
            raise MeshCoreRadioError(
                f"Could not list configured channels: {error}"
            ) from error
        return channels

    async def debug_channels(self) -> list[dict[str, Any]]:
        if self.meshcore is None:
            raise MeshCoreRadioError("Radio is not connected.")

        diagnostics: list[dict[str, Any]] = []
        for channel_index in range(self.max_channels):
            result = await self.meshcore.commands.get_channel(channel_index)
            response_type = str(getattr(result, "type", "unknown"))
            payload = getattr(result, "payload", {}) or {}
            if not isinstance(payload, dict):
                payload = {"value": str(payload)}

            sanitized = {}
            for key, value in payload.items():
                if key.lower() in {"channel_secret", "private_key", "secret", "pin"}:
                    sanitized[key] = "<redacted>"
                elif isinstance(value, bytes):
                    sanitized[key] = f"<bytes:{len(value)}>"
                else:
                    sanitized[key] = value

            diagnostics.append(
                {
                    "slot": channel_index,
                    "response_type": response_type,
                    "is_error": self._is_error(result),
                    "payload": sanitized,
                }
            )
        return diagnostics

    async def get_radio_info(self) -> dict[str, Any]:
        if self.meshcore is None:
            raise MeshCoreRadioError("Radio is not connected.")
        try:
            result = await self.meshcore.commands.send_appstart()
            if self._is_error(result):
                raise MeshCoreRadioError(
                    f"Could not read radio settings: {result.payload}"
                )
            payload = getattr(result, "payload", {}) or {}
            if not isinstance(payload, dict):
                raise MeshCoreRadioError("Radio returned invalid settings.")
            return {
                "radio_name": payload.get("name")
                or payload.get("adv_name")
                or "Unknown",
                "frequency": payload.get("radio_freq"),
                "bandwidth": payload.get("radio_bw"),
                "spreading_factor": payload.get("radio_sf"),
                "coding_rate": payload.get("radio_cr"),
                "tx_power": payload.get("tx_power"),
            }
        except MeshCoreRadioError:
            raise
        except Exception as error:
            raise MeshCoreRadioError(
                f"Could not read radio settings: {error}"
            ) from error

    async def set_node_name(self, name: str, confirmed: bool = False) -> dict[str, Any]:
        name = name.strip()
        if not name:
            raise MeshCoreRadioError("Radio name cannot be empty.")
        current = await self.get_radio_info()
        if current["radio_name"] != name and not confirmed:
            raise MeshCoreRadioError(
                f"Confirmation required to replace radio name "
                f"{current['radio_name']!r} with {name!r}."
            )
        try:
            result = await self.meshcore.commands.set_name(name)
        except Exception as error:
            raise MeshCoreRadioError(
                f"Could not set radio name: {error}"
            ) from error
        self._raise_send_error(result, "set radio name")

        verified = await self.get_radio_info()
        if verified["radio_name"] != name:
            raise MeshCoreRadioError(
                "Radio name verification failed after the setting was applied."
            )
        return verified

    async def set_radio_settings(
        self,
        frequency: float,
        bandwidth: float,
        spreading_factor: int,
        coding_rate: int,
        confirmed: bool = False,
    ) -> dict[str, Any]:
        if spreading_factor < 7 or spreading_factor > 12:
            raise MeshCoreRadioError("Spreading factor must be between 7 and 12.")
        if coding_rate < 5 or coding_rate > 8:
            raise MeshCoreRadioError("Coding rate must be between 5 and 8.")

        current = await self.get_radio_info()
        differs = (
            current["frequency"] is not None
            and (
                float(current["frequency"]) != frequency
                or float(current["bandwidth"]) != bandwidth
                or int(current["spreading_factor"]) != spreading_factor
                or int(current["coding_rate"]) != coding_rate
            )
        )
        if differs and not confirmed:
            raise MeshCoreRadioError(
                "Confirmation required to replace the existing RF settings."
            )

        try:
            result = await self.meshcore.commands.set_radio(
                frequency, bandwidth, spreading_factor, coding_rate
            )
        except Exception as error:
            raise MeshCoreRadioError(
                f"Could not set radio parameters: {error}"
            ) from error
        self._raise_send_error(result, "set radio parameters")

        verified = await self.get_radio_info()
        if (
            float(verified["frequency"]) != frequency
            or float(verified["bandwidth"]) != bandwidth
            or int(verified["spreading_factor"]) != spreading_factor
            or int(verified["coding_rate"]) != coding_rate
        ):
            raise MeshCoreRadioError(
                "Radio parameter verification failed after the setting was applied."
            )
        return verified

    async def join_hash_channel(
        self, channel_name: str, confirmed: bool = False
    ) -> dict[str, Any]:
        if not channel_name.startswith("#"):
            raise MeshCoreRadioError(
                "Channel name must begin with #."
            )
        if not channel_name.strip():
            raise MeshCoreRadioError("Channel name cannot be empty.")
        if not confirmed:
            raise MeshCoreRadioError(
                "Confirmation required before configuring a hashtag channel."
            )

        existing_channels = await self.list_channels()
        for channel in existing_channels:
            if channel["name"] == channel_name:
                return channel

        available_slot = next(
            (index for index in range(self.max_channels)
             if not any(channel["index"] == index for channel in existing_channels)),
            None,
        )
        if available_slot is None:
            raise MeshCoreRadioError(
                "No available channel slot; no channel was overwritten."
            )

        secret = hashlib.sha256(channel_name.encode("utf-8")).digest()[:16]
        try:
            result = await self.meshcore.commands.set_channel(
                available_slot, channel_name, secret
            )
        except Exception as error:
            raise MeshCoreRadioError(
                f"Could not configure channel: {error}"
            ) from error
        self._raise_send_error(result, "configure channel")

        verified_channels = await self.list_channels()
        verified = next(
            (channel for channel in verified_channels
             if channel["index"] == available_slot),
            None,
        )
        if verified is None or verified["name"] != channel_name:
            raise MeshCoreRadioError(
                "Channel verification failed after the setting was applied."
            )
        return verified

    async def list_contacts(self) -> list[dict[str, Any]]:
        if self.meshcore is None:
            raise MeshCoreRadioError("Radio is not connected.")
        try:
            result = await self.meshcore.commands.get_contacts()
            if self._is_error(result):
                raise MeshCoreRadioError(
                    f"Could not list contacts: {result.payload}"
                )
            payload = getattr(result, "payload", {}) or {}
            if isinstance(payload, dict):
                contacts = payload.values()
            elif isinstance(payload, list):
                contacts = payload
            else:
                contacts = []

            visible_contacts = []
            for contact in contacts:
                if not isinstance(contact, dict):
                    continue
                public_key = contact.get("public_key")
                visible_contacts.append(
                    {
                        "name": contact.get("adv_name")
                        or contact.get("name")
                        or "Unknown",
                        "public_key_prefix": (
                            public_key[:12] if isinstance(public_key, str) else ""
                        ),
                    }
                )
            return visible_contacts
        except MeshCoreRadioError:
            raise
        except Exception as error:
            raise MeshCoreRadioError(
                f"Could not list direct-message contacts: {error}"
            ) from error

    def subscribe_channel_messages(self, callback: Callable[[dict[str, Any]], Any]) -> Any:
        return self._subscribe(EventType.CHANNEL_MSG_RECV, callback)

    def subscribe_direct_messages(self, callback: Callable[[dict[str, Any]], Any]) -> Any:
        return self._subscribe(EventType.CONTACT_MSG_RECV, callback)

    def subscribe_rx_log_messages(self, callback: Callable[[dict[str, Any]], Any]) -> Any:
        return self._subscribe_rx_log(EventType.RX_LOG_DATA, callback)

    def _subscribe_rx_log(
        self,
        event_type: Any,
        callback: Callable[[dict[str, Any]], Any],
    ) -> Any:
        if self.meshcore is None:
            raise MeshCoreRadioError("Radio is not connected.")
        if EventType is None:
            raise MeshCoreRadioError("The meshcore package is not installed.")

        def on_event(event: Any) -> Any:
            payload = getattr(event, "payload", {}) or {}
            if not isinstance(payload, dict):
                payload = {"text": str(payload)}
            safe_payload = self._safe_metadata(payload)
            if asyncio.iscoroutinefunction(callback):
                task = asyncio.create_task(callback(safe_payload))
                self._callback_tasks.add(task)
                task.add_done_callback(self._callback_tasks.discard)
                return task
            return callback(safe_payload)

        subscription = self.meshcore.subscribe(event_type, on_event)
        self.rx_log_subscriptions.append(subscription)
        return subscription

    async def start_auto_message_fetching(self) -> None:
        if self.meshcore is None:
            raise MeshCoreRadioError("Radio is not connected.")
        if self._auto_fetch_started:
            return
        start = getattr(self.meshcore, "start_auto_message_fetching", None)
        if not callable(start):
            raise MeshCoreRadioError(
                "The installed meshcore package does not support automatic message fetching."
            )
        await start()
        self._auto_fetch_started = True

    async def _stop_auto_message_fetching(self) -> None:
        if self.meshcore is None:
            self._auto_fetch_started = False
            return
        stop = getattr(self.meshcore, "stop_auto_message_fetching", None)
        if callable(stop) and self._auto_fetch_started:
            await stop()
        self._auto_fetch_started = False

    def _subscribe(
        self, event_type: Any, callback: Callable[[dict[str, Any]], Any]
    ) -> Any:
        if self.meshcore is None:
            raise MeshCoreRadioError("Radio is not connected.")
        if EventType is None:
            raise MeshCoreRadioError("The meshcore package is not installed.")

        def on_event(event: Any) -> Any:
            payload = getattr(event, "payload", {}) or {}
            if not isinstance(payload, dict):
                payload = {"text": str(payload)}
            safe_payload = self._safe_metadata(payload)
            logger.debug(
                "Incoming meshcore event type=%s payload=%s",
                getattr(event, "type", event_type),
                self._safe_debug_payload(safe_payload),
            )
            if asyncio.iscoroutinefunction(callback):
                task = asyncio.create_task(callback(safe_payload))
                self._callback_tasks.add(task)
                task.add_done_callback(self._callback_tasks.discard)
                return task
            return callback(safe_payload)

        subscription = self.meshcore.subscribe(event_type, on_event)
        self.channel_subscriptions.append(subscription)
        return subscription

    @staticmethod
    def _safe_metadata(payload: dict[str, Any]) -> dict[str, Any]:
        excluded = {
            "public_key",
            "private_key",
            "secret",
            "channel_secret",
            "pin",
        }
        return {
            key: value
            for key, value in payload.items()
            if key not in excluded
        }

    @staticmethod
    def _safe_debug_payload(payload: dict[str, Any]) -> dict[str, Any]:
        sanitized: dict[str, Any] = {}
        for key, value in payload.items():
            key_text = str(key)
            if any(mark in key_text.lower() for mark in ("secret", "private", "password", "pin")):
                sanitized[key_text] = "<redacted>"
                continue
            if isinstance(value, bytes):
                sanitized[key_text] = "<bytes>"
            elif isinstance(value, str):
                text = "".join(
                    character if character.isprintable() else "?"
                    for character in value
                )
                sanitized[key_text] = text[:500]
            else:
                sanitized[key_text] = value
        return sanitized

    async def send_channel_message(
        self,
        channel_index: int,
        message: str,
        timestamp: int | None = None,
    ) -> dict[str, Any]:
        if self.meshcore is None:
            raise MeshCoreRadioError("Radio is not connected.")
        if not message.strip():
            raise MeshCoreRadioError("Channel message cannot be empty.")
        try:
            if timestamp is None:
                result = await self.meshcore.commands.send_chan_msg(
                    channel_index, message
                )
            else:
                result = await self.meshcore.commands.send_chan_msg(
                    channel_index, message, timestamp=timestamp
                )
        except Exception as error:
            raise MeshCoreRadioError(
                f"Could not send channel message: {error}"
            ) from error
        return self._send_result(result)

    async def send_direct_message(self, destination: str, message: str) -> dict[str, Any]:
        if self.meshcore is None:
            raise MeshCoreRadioError("Radio is not connected.")
        if not message.strip():
            raise MeshCoreRadioError("Direct message cannot be empty.")

        destination_value: Any = destination
        contact = await self._find_contact(destination)
        if contact is not None:
            destination_value = contact

        try:
            result = await self.meshcore.commands.send_msg(destination_value, message)
        except Exception as error:
            raise MeshCoreRadioError(
                f"Could not send direct message: {error}"
            ) from error
        return self._send_result(result)

    async def _find_contact(self, destination: str) -> Any | None:
        try:
            result = await self.meshcore.commands.get_contacts()
        except Exception:
            return None
        if self._is_error(result):
            return None
        payload = getattr(result, "payload", {}) or {}
        contacts = payload.values() if isinstance(payload, dict) else payload
        if not isinstance(contacts, (list, tuple)):
            contacts = list(contacts)

        destination_lower = destination.lower()
        for contact in contacts:
            if not isinstance(contact, dict):
                continue
            name = str(
                contact.get("adv_name") or contact.get("name") or ""
            ).lower()
            public_key = contact.get("public_key")
            prefix = public_key[:12] if isinstance(public_key, str) else ""
            if name == destination_lower or destination_lower == prefix.lower():
                return contact
        return None

    def _send_result(self, result: Any) -> dict[str, Any]:
        if self._is_error(result):
            raise MeshCoreRadioError(
                f"Radio rejected the message: {getattr(result, 'payload', 'Unknown error')}"
            )
        payload = getattr(result, "payload", {}) or {}
        safe_payload = (
            self._safe_metadata(payload) if isinstance(payload, dict) else {"result": str(payload)}
        )
        return safe_payload

    def _raise_send_error(self, result: Any, operation: str) -> None:
        if self._is_error(result):
            raise MeshCoreRadioError(
                f"Radio rejected the request to {operation}: "
                f"{getattr(result, 'payload', 'Unknown error')}"
            )

    @staticmethod
    def _is_error(result: Any) -> bool:
        result_type = getattr(result, "type", None)
        result_type_value = getattr(result_type, "value", result_type)
        if result_type_value in {"error", "command_error", "ERROR"}:
            return True
        if EventType is not None:
            if result_type == getattr(EventType, "ERROR", None):
                return True
        return bool(getattr(result, "is_error", lambda: False)())
