"""Home Assistant MQTT Discovery 및 상태 발행 브리지."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable, Coroutine
from typing import Any

import paho.mqtt.client as mqtt

from .const import ADDON_NAME, ADDON_VERSION, KNOWN_KO_SLUGS, UTILITIES, format_month_label
from .storage import AptreeCacheStorage

_LOGGER = logging.getLogger(__name__)


class MqttBridge:
    """Aptree 관리비 데이터를 HA MQTT Discovery 엔티티로 발행한다."""

    def __init__(
        self,
        host: str,
        port: int,
        username: str,
        password: str,
        topic_prefix: str,
        loop: asyncio.AbstractEventLoop,
        on_command: Callable[[str], Coroutine[Any, Any, None]],
    ) -> None:
        self._host = host
        self._port = int(port)
        self._username = username
        self._password = password
        self._prefix = topic_prefix.strip("/") or "aptree"
        self._loop = loop
        self._on_command = on_command
        self._connected = False
        self._storage_ref: AptreeCacheStorage | None = None

        self._client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"ha-addon-{self._prefix}",
            protocol=mqtt.MQTTv311,
        )
        if self._username:
            self._client.username_pw_set(self._username, self._password or None)

        self._avail_topic = f"{self._prefix}/status"
        self._cmd_topic = f"{self._prefix}/command"

        self._client.will_set(self._avail_topic, payload="offline", qos=1, retain=True)
        self._client.on_connect = self._handle_connect
        self._client.on_disconnect = self._handle_disconnect
        self._client.on_message = self._handle_message

    @property
    def is_connected(self) -> bool:
        return self._connected

    def start(self, storage: AptreeCacheStorage) -> None:
        self._storage_ref = storage
        _LOGGER.info("MQTT 브로커 연결 시도: %s:%s", self._host, self._port)
        self._client.connect_async(self._host, self._port, keepalive=60)
        self._client.loop_start()

    def stop(self) -> None:
        try:
            if self._connected:
                self._client.publish(self._avail_topic, "offline", qos=1, retain=True)
            self._client.loop_stop()
            self._client.disconnect()
        except Exception as err:
            _LOGGER.debug("MQTT 종료 중 예외 무시: %s", err)

    def _handle_connect(
        self,
        client: mqtt.Client,
        userdata: Any,
        flags: Any,
        reason_code: Any,
        properties: Any = None,
    ) -> None:
        if reason_code == 0:
            self._connected = True
            _LOGGER.info("MQTT 브로커 연결 성공 (%s:%s)", self._host, self._port)
            client.publish(self._avail_topic, "online", qos=1, retain=True)
            client.subscribe(self._cmd_topic, qos=1)
            if self._storage_ref is not None:
                self.publish_all(self._storage_ref)
        else:
            _LOGGER.error("MQTT 연결 실패 (reason_code=%s)", reason_code)

    def _handle_disconnect(
        self,
        client: mqtt.Client,
        userdata: Any,
        disconnect_flags: Any,
        reason_code: Any,
        properties: Any = None,
    ) -> None:
        self._connected = False
        if reason_code != 0:
            _LOGGER.warning("MQTT 연결 끊김 (reason_code=%s) — 자동 재연결 대기", reason_code)

    def _handle_message(self, client: mqtt.Client, userdata: Any, msg: mqtt.MQTTMessage) -> None:
        payload = msg.payload.decode("utf-8", errors="ignore").strip()
        if not payload:
            return
        _LOGGER.info("MQTT 명령 수신: %s", payload)
        asyncio.run_coroutine_threadsafe(self._on_command(payload), self._loop)

    def _device_info(self) -> dict[str, Any]:
        return {
            "identifiers": [f"{self._prefix}_addon"],
            "name": ADDON_NAME,
            "manufacturer": "Aptree",
            "model": "Aptree Management Fee Add-on",
            "sw_version": ADDON_VERSION,
        }

    def _publish(self, topic: str, payload: Any, retain: bool = True) -> None:
        if isinstance(payload, (dict, list)):
            data = json.dumps(payload, ensure_ascii=False)
        elif payload is None:
            data = "None"
        else:
            data = str(payload)
        self._client.publish(topic, data, qos=1, retain=retain)

    def publish_all(self, storage: AptreeCacheStorage) -> None:
        """Discovery 설정과 최신 고지서 센서 상태를 모두 발행한다."""
        self._storage_ref = storage
        if not self._connected:
            _LOGGER.debug("MQTT 미연결 상태 — 연결 후 자동 발행됩니다.")
            return

        device = self._device_info()
        latest_bill = storage.get_latest_bill()
        latest_month = storage.latest_month

        # 1. 메타 센서: sensor.aptree_target_month (신규 고지서 알림 트리거 핵심 센서)
        target_state_topic = f"{self._prefix}/meta/target_month"
        target_attr_topic = f"{self._prefix}/meta/target_month/attributes"
        self._publish(
            f"homeassistant/sensor/{self._prefix}/target_month/config",
            {
                "name": "조회 년월",
                "unique_id": f"{self._prefix}_addon_target_month",
                "object_id": "aptree_target_month",
                "default_entity_id": "sensor.aptree_target_month",
                "icon": "mdi:calendar-month",
                "state_topic": target_state_topic,
                "json_attributes_topic": target_attr_topic,
                "availability_topic": self._avail_topic,
                "device": device,
            },
        )
        self._publish(target_state_topic, latest_month if latest_month else "None")
        self._publish(
            target_attr_topic,
            {
                "month_label": format_month_label(latest_month) if latest_month else None,
                "previous_month": storage.previous_month,
                "total_fee": latest_bill.get("total_fee") if latest_bill else None,
                "archived_months_count": storage.count_bills(),
                "available_years": storage.available_years(),
                "last_checked_kst": storage.last_checked_kst,
                "last_updated_kst": storage.last_updated_kst,
            },
        )

        # 2. 메타 센서: sensor.aptree_last_updated
        updated_state_topic = f"{self._prefix}/meta/last_updated"
        self._publish(
            f"homeassistant/sensor/{self._prefix}/last_updated/config",
            {
                "name": "최근 갱신일시",
                "unique_id": f"{self._prefix}_addon_last_updated",
                "object_id": "aptree_last_updated",
                "default_entity_id": "sensor.aptree_last_updated",
                "icon": "mdi:clock-check-outline",
                "state_topic": updated_state_topic,
                "availability_topic": self._avail_topic,
                "device": device,
            },
        )
        self._publish(
            updated_state_topic,
            storage.last_updated_kst or storage.last_checked_kst or "None",
        )

        # 3. 4대 공과금 (요금 + 사용량)
        latest_utils = latest_bill.get("utilities", {}) if latest_bill else {}
        for u_name, u_meta in UTILITIES.items():
            slug = u_meta["slug"]
            u_data = latest_utils.get(slug)

            # 요금 센서
            fee_topic = f"{self._prefix}/utility/{slug}/fee"
            self._publish(
                f"homeassistant/sensor/{self._prefix}/{slug}_fee/config",
                {
                    "name": f"{u_name} 요금",
                    "unique_id": f"{self._prefix}_addon_{slug}_fee",
                    "object_id": f"aptree_{slug}_fee",
                    "default_entity_id": f"sensor.aptree_{slug}_fee",
                    "unit_of_measurement": "원",
                    "state_class": "measurement",
                    "icon": u_meta["icon_fee"],
                    "state_topic": fee_topic,
                    "availability_topic": self._avail_topic,
                    "device": device,
                },
            )
            self._publish(fee_topic, u_data["fee"] if u_data else (0 if latest_bill else None))

            # 사용량 센서
            val_topic = f"{self._prefix}/utility/{slug}/value"
            unit = u_data.get("unit") if u_data and u_data.get("unit") else u_meta["default_unit"]
            self._publish(
                f"homeassistant/sensor/{self._prefix}/{slug}_value/config",
                {
                    "name": f"{u_name} 사용량",
                    "unique_id": f"{self._prefix}_addon_{slug}_value",
                    "object_id": f"aptree_{slug}_value",
                    "default_entity_id": f"sensor.aptree_{slug}_value",
                    "unit_of_measurement": unit,
                    "state_class": "measurement",
                    "icon": u_meta["icon_value"],
                    "state_topic": val_topic,
                    "availability_topic": self._avail_topic,
                    "device": device,
                },
            )
            self._publish(val_topic, u_data["value"] if u_data else (0.0 if latest_bill else None))

        # 4. 일반 관리비 항목 (KNOWN_KO_SLUGS + 캐시에 등장한 모든 항목, 단 공과금 오파싱 찌꺼기 제외)
        all_items: dict[str, str] = {slug: ko for ko, slug in KNOWN_KO_SLUGS.items()}
        for slug, name_ko in storage.get_all_known_item_slugs().items():
            if slug in ("nanbangm", "jeongik", "onsum", "sudot"):
                continue
            all_items[slug] = name_ko

        # 이전 버전에서 생성되었을 수 있는 공과금 오파싱 센서 자동 정리
        for junk_slug in ("nanbangm",):
            self._client.publish(
                f"homeassistant/sensor/{self._prefix}/{junk_slug}_fee/config",
                "",
                qos=1,
                retain=True,
            )

        latest_items = latest_bill.get("items", {}) if latest_bill else {}
        prev_bill = storage.get_bill(storage.previous_month) if storage.previous_month else None

        for slug, name_ko in all_items.items():
            item_topic = f"{self._prefix}/item/{slug}/fee"
            cfg: dict[str, Any] = {
                "name": f"{name_ko} 요금",
                "unique_id": f"{self._prefix}_addon_{slug}_fee",
                "object_id": f"aptree_{slug}_fee",
                "default_entity_id": f"sensor.aptree_{slug}_fee",
                "unit_of_measurement": "원",
                "state_class": "measurement",
                "icon": "mdi:cash-multiple" if slug == "dangweolbugwageum" else "mdi:cash",
                "state_topic": item_topic,
                "availability_topic": self._avail_topic,
                "device": device,
            }
            if slug == "dangweolbugwageum":
                attr_topic = f"{self._prefix}/item/{slug}/attributes"
                cfg["json_attributes_topic"] = attr_topic
                cur_fee = latest_items.get(slug, {}).get("fee")
                prev_fee = prev_bill.get("total_fee") if prev_bill else None
                diff = (
                    (cur_fee - prev_fee)
                    if isinstance(cur_fee, int) and isinstance(prev_fee, int)
                    else None
                )
                self._publish(
                    attr_topic,
                    {
                        "month": latest_month,
                        "month_label": format_month_label(latest_month) if latest_month else None,
                        "previous_month": storage.previous_month,
                        "prev_total_fee": prev_fee,
                        "diff_from_prev": diff,
                        "history": storage.get_recent_total_history(limit=12),
                    },
                )

            self._publish(f"homeassistant/sensor/{self._prefix}/{slug}_fee/config", cfg)
            item_val = latest_items.get(slug, {}).get("fee")
            self._publish(item_topic, item_val if item_val is not None else None)

        # 5. 수동 제어 버튼
        buttons = [
            (
                "check_latest",
                "최신 고지서 확인",
                "mdi:file-document-refresh-outline",
                "check_latest",
            ),
            (
                "force_refresh_latest",
                "최신 고지서 강제 재조회",
                "mdi:refresh",
                "force_refresh_latest",
            ),
        ]
        for btn_key, btn_name, btn_icon, payload_press in buttons:
            self._publish(
                f"homeassistant/button/{self._prefix}/{btn_key}/config",
                {
                    "name": btn_name,
                    "unique_id": f"{self._prefix}_addon_btn_{btn_key}",
                    "object_id": f"aptree_{btn_key}",
                    "default_entity_id": f"button.aptree_{btn_key}",
                    "icon": btn_icon,
                    "command_topic": self._cmd_topic,
                    "payload_press": payload_press,
                    "availability_topic": self._avail_topic,
                    "device": device,
                },
            )

        _LOGGER.info(
            "MQTT 발행 완료 (최신 고지서: %s, 항목 %d개 + 공과금 4종 + 버튼 2개)",
            latest_month or "없음",
            len(all_items),
        )
