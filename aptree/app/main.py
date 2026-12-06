"""Aptree HA 애드온 메인 진입점 및 동기화 스케줄러."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import aiohttp
from aiohttp import web

from .client import AptreeClient
from .const import (
    ADDON_VERSION,
    DEFAULT_COMPLEX_ID,
    DEFAULT_MQTT_TOPIC_PREFIX,
    DEFAULT_REQUEST_DELAY_SECONDS,
    DEFAULT_SYNC_INTERVAL_MINUTES,
    KST,
    LATEST_LOOKBACK_MONTHS,
)
from .mqtt_bridge import MqttBridge
from .storage import AptreeCacheStorage
from .web import create_web_app

_LOGGER = logging.getLogger("aptree")
OPTIONS_PATH = Path("/data/options.json")
CACHE_PATH = Path("/data/cache.json")


class MemoryLogHandler(logging.Handler):
    """웹 UI 로그 뷰어용 최근 로그 링 버퍼."""

    def __init__(self, max_entries: int = 300) -> None:
        super().__init__()
        self._buffer: deque[dict[str, str]] = deque(maxlen=max_entries)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = self.format(record)
            self._buffer.append(
                {
                    "time": datetime.fromtimestamp(record.created, tz=KST).strftime(
                        "%Y-%m-%d %H:%M:%S"
                    ),
                    "level": record.levelname,
                    "message": msg,
                }
            )
        except Exception:
            pass

    def get_logs(self) -> list[dict[str, str]]:
        return list(self._buffer)


def _load_options() -> dict[str, Any]:
    if OPTIONS_PATH.exists():
        return json.loads(OPTIONS_PATH.read_text(encoding="utf-8"))
    return {}


async def _discover_supervisor_mqtt() -> dict[str, Any]:
    """Supervisor API에서 Mosquitto MQTT 접속 정보를 자동 조회한다."""
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        return {}
    url = "http://supervisor/services/mqtt"
    headers = {"Authorization": f"Bearer {token}"}
    try:
        timeout = aiohttp.ClientTimeout(total=10)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url, headers=headers) as resp:
                if resp.status == 200:
                    payload = await resp.json()
                    data = payload.get("data") or {}
                    _LOGGER.info(
                        "Supervisor MQTT 서비스 자동 감지 성공: %s:%s",
                        data.get("host"),
                        data.get("port"),
                    )
                    return data
    except Exception as err:
        _LOGGER.warning("Supervisor MQTT 자동 감지 실패: %s", err)
    return {}


def _recent_candidate_months(now: datetime, count: int = LATEST_LOOKBACK_MONTHS) -> list[str]:
    """현재 월부터 과거 count개월의 YYYYMM 목록을 최신순으로 반환한다."""
    year = now.year
    month = now.month
    result: list[str] = []
    for _ in range(count):
        result.append(f"{year:04d}{month:02d}")
        month -= 1
        if month == 0:
            month = 12
            year -= 1
    return result


class AptreeAddonService:
    """애드온 핵심 서비스: 아카이브, 동기화 스케줄러, MQTT 브리지, 웹 UI 연동."""

    def __init__(self, options: dict[str, Any], log_handler: MemoryLogHandler) -> None:
        self.options = options
        self.log_handler = log_handler
        self.storage = AptreeCacheStorage(CACHE_PATH)
        self.client = AptreeClient(
            username=str(options.get("username", "")),
            password=str(options.get("password", "")),
            complex_id=str(options.get("complex_id", DEFAULT_COMPLEX_ID)),
            request_delay_seconds=int(
                options.get("request_delay_seconds", DEFAULT_REQUEST_DELAY_SECONDS)
            ),
        )
        self.sync_interval_minutes = int(
            options.get("sync_interval_minutes", DEFAULT_SYNC_INTERVAL_MINUTES)
        )
        self.request_delay_seconds = int(
            options.get("request_delay_seconds", DEFAULT_REQUEST_DELAY_SECONDS)
        )
        self.complex_id = str(options.get("complex_id", DEFAULT_COMPLEX_ID))
        self.mqtt: MqttBridge | None = None

        self._sync_lock = asyncio.Lock()
        self.sync_in_progress = False
        self.sync_status_text = "대기 중"
        self.last_error: str | None = None
        self.next_sync_kst: str | None = None
        self._stop_event = asyncio.Event()

    def get_status_payload(self) -> dict[str, Any]:
        latest_bill = self.storage.get_latest_bill()
        return {
            "version": ADDON_VERSION,
            "complex_id": self.complex_id,
            "sync_in_progress": self.sync_in_progress,
            "sync_status_text": self.sync_status_text,
            "last_error": self.last_error,
            "sync_interval_minutes": self.sync_interval_minutes,
            "request_delay_seconds": self.request_delay_seconds,
            "next_sync_kst": self.next_sync_kst,
            "mqtt_connected": self.mqtt.is_connected if self.mqtt else False,
            "latest_month": self.storage.latest_month,
            "previous_month": self.storage.previous_month,
            "latest_total_fee": latest_bill.get("total_fee") if latest_bill else None,
            "last_checked_kst": self.storage.last_checked_kst,
            "last_updated_kst": self.storage.last_updated_kst,
            "archived_months_count": self.storage.count_bills(),
            "available_years": self.storage.available_years(),
            "available_months": self.storage.available_months(),
        }

    async def handle_mqtt_command(self, command: str) -> None:
        if command == "check_latest":
            asyncio.create_task(self.run_sync(mode="latest", force=False))
        elif command == "force_refresh_latest":
            asyncio.create_task(self.run_sync(mode="latest", force=True))
        else:
            _LOGGER.warning("알 수 없는 MQTT 명령: %s", command)

    async def run_sync(
        self,
        mode: str = "latest",
        target_month: str | None = None,
        target_year: int | None = None,
        force: bool = False,
    ) -> dict[str, Any]:
        """동기화 실행 (동시 실행 방지 + 완료 시 HTTP 세션 완전 종료)."""
        if not self.options.get("username") or not self.options.get("password"):
            msg = "애드온 설정에 Aptree 아이디/비밀번호가 입력되지 않았습니다."
            self.last_error = msg
            _LOGGER.warning(msg)
            return {"ok": False, "error": msg}

        if self._sync_lock.locked():
            return {"ok": False, "error": "이미 동기화가 진행 중입니다."}

        async with self._sync_lock:
            self.sync_in_progress = True
            self.last_error = None
            fetched_months: list[str] = []
            skipped_months: list[str] = []
            new_latest_detected = False

            try:
                if mode == "latest":
                    self.sync_status_text = "최신 고지서 확인 중..."
                    now = datetime.now(KST)
                    candidates = _recent_candidate_months(now, LATEST_LOOKBACK_MONTHS)
                    cached_latest = self.storage.latest_month

                    if force and cached_latest:
                        # 강제 재조회: 현재 월 + 기존 최신 월까지 확인
                        _LOGGER.info("최신 고지서 강제 재조회 시작 (후보: %s)", ", ".join(candidates))
                        for yyyymm in candidates:
                            self.sync_status_text = f"{yyyymm} 고지서 조회 중..."
                            bill = await self.client.fetch_bill(yyyymm)
                            if bill:
                                is_new = self.storage.put_bill(yyyymm, bill)
                                new_latest_detected = new_latest_detected or is_new
                                fetched_months.append(yyyymm)
                                break
                    else:
                        _LOGGER.info(
                            "최신 고지서 확인 시작 (현재 보관 최신: %s, 후보: %s)",
                            cached_latest or "없음",
                            ", ".join(candidates),
                        )
                        for yyyymm in candidates:
                            # 이미 보관된 최신 월에 도달하면 즉시 중단 (불필요한 조회 차단)
                            if cached_latest and yyyymm <= cached_latest:
                                _LOGGER.info(
                                    "%s은(는) 이미 보관된 최신 고지서(%s)입니다. 추가 조회를 생략합니다.",
                                    yyyymm,
                                    cached_latest,
                                )
                                skipped_months.append(yyyymm)
                                break

                            self.sync_status_text = f"{yyyymm} 신규 고지서 확인 중..."
                            bill = await self.client.fetch_bill(yyyymm)
                            if bill:
                                is_new = self.storage.put_bill(yyyymm, bill)
                                new_latest_detected = new_latest_detected or is_new
                                fetched_months.append(yyyymm)
                                _LOGGER.info("신규 고지서 %s 저장 완료!", yyyymm)
                                break

                    self.storage.mark_checked()

                elif mode == "month":
                    if not target_month or len(target_month) != 6 or not target_month.isdigit():
                        raise ValueError("연월 형식이 올바르지 않습니다 (YYYYMM).")
                    if self.storage.has_bill(target_month) and not force:
                        _LOGGER.info("%s 고지서는 이미 보관 중입니다 (강제 재조회 비활성).", target_month)
                        skipped_months.append(target_month)
                    else:
                        self.sync_status_text = f"{target_month} 고지서 가져오는 중..."
                        bill = await self.client.fetch_bill(target_month)
                        if bill:
                            is_new = self.storage.put_bill(target_month, bill)
                            new_latest_detected = new_latest_detected or is_new
                            fetched_months.append(target_month)
                        else:
                            self.storage.mark_checked()

                elif mode == "year":
                    if not target_year or target_year < 2015 or target_year > 2100:
                        raise ValueError("연도 값이 올바르지 않습니다.")
                    now = datetime.now(KST)
                    max_month = now.month if target_year == now.year else 12
                    months_to_check = [f"{target_year:04d}{m:02d}" for m in range(1, max_month + 1)]
                    _LOGGER.info(
                        "%d년 고지서 일괄 수집 시작 (대상 %d개월, 강제=%s)",
                        target_year,
                        len(months_to_check),
                        force,
                    )
                    for idx, yyyymm in enumerate(months_to_check, start=1):
                        if self.storage.has_bill(yyyymm) and not force:
                            skipped_months.append(yyyymm)
                            continue
                        self.sync_status_text = (
                            f"{target_year}년 수집 중 ({idx}/{len(months_to_check)}: {yyyymm})..."
                        )
                        bill = await self.client.fetch_bill(yyyymm)
                        if bill:
                            is_new = self.storage.put_bill(yyyymm, bill)
                            new_latest_detected = new_latest_detected or is_new
                            fetched_months.append(yyyymm)
                    self.storage.mark_checked()

                else:
                    raise ValueError(f"지원하지 않는 동기화 모드: {mode}")

                if self.mqtt and (fetched_months or mode == "latest"):
                    self.mqtt.publish_all(self.storage)

                if new_latest_detected:
                    _LOGGER.info(
                        "★ 신규 관리비 고지서 감지됨! 최신 월: %s (MQTT sensor.aptree_target_month 갱신 완료)",
                        self.storage.latest_month,
                    )

                return {
                    "ok": True,
                    "mode": mode,
                    "fetched_months": fetched_months,
                    "skipped_months": skipped_months,
                    "new_latest_detected": new_latest_detected,
                    "latest_month": self.storage.latest_month,
                }

            except Exception as err:
                self.last_error = str(err)
                _LOGGER.error("동기화 오류 (%s): %s", mode, err)
                return {"ok": False, "error": str(err)}

            finally:
                # 요청 완료 후 외부 서버 연결을 완전히 종료한다.
                await self.client.close()
                self.sync_in_progress = False
                self.sync_status_text = "대기 중"

    async def scheduler_loop(self) -> None:
        """주기적으로 최신 고지서 발급 여부만 가볍게 확인한다."""
        if self.sync_interval_minutes <= 0:
            self.next_sync_kst = "수동 모드 (자동 동기화 꺼짐)"
            _LOGGER.info("자동 동기화 비활성(sync_interval_minutes=0) — 수동 모드로 동작합니다.")
            await self._stop_event.wait()
            return

        interval_sec = self.sync_interval_minutes * 60
        while not self._stop_event.is_set():
            next_dt = datetime.now(KST) + timedelta(seconds=interval_sec)
            self.next_sync_kst = next_dt.strftime("%Y-%m-%d %H:%M:%S")
            _LOGGER.info(
                "다음 자동 고지서 확인 예정: %s (%d분 후)",
                self.next_sync_kst,
                self.sync_interval_minutes,
            )
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=interval_sec)
                break
            except asyncio.TimeoutError:
                await self.run_sync(mode="latest", force=False)

    async def start(self) -> None:
        loop = asyncio.get_running_loop()
        self.storage.load()

        # MQTT 설정 (옵션 우선, 비어 있으면 Supervisor 자동 감지)
        mqtt_host = str(self.options.get("mqtt_host") or "").strip()
        mqtt_port = int(self.options.get("mqtt_port") or 1883)
        mqtt_user = str(self.options.get("mqtt_username") or "").strip()
        mqtt_pass = str(self.options.get("mqtt_password") or "")
        mqtt_prefix = str(self.options.get("mqtt_topic_prefix") or DEFAULT_MQTT_TOPIC_PREFIX)

        if not mqtt_host:
            sup_mqtt = await _discover_supervisor_mqtt()
            mqtt_host = str(sup_mqtt.get("host") or "core-mosquitto")
            mqtt_port = int(sup_mqtt.get("port") or 1883)
            mqtt_user = mqtt_user or str(sup_mqtt.get("username") or "")
            mqtt_pass = mqtt_pass or str(sup_mqtt.get("password") or "")

        self.mqtt = MqttBridge(
            host=mqtt_host,
            port=mqtt_port,
            username=mqtt_user,
            password=mqtt_pass,
            topic_prefix=mqtt_prefix,
            loop=loop,
            on_command=self.handle_mqtt_command,
        )
        self.mqtt.start(self.storage)

        # Ingress 웹 서버 시작 (access_log=None 으로 불필요한 접근 로그 제거)
        web_app = create_web_app(self)
        runner = web.AppRunner(web_app, access_log=None)
        await runner.setup()
        site = web.TCPSite(runner, host="0.0.0.0", port=8099)
        await site.start()
        _LOGGER.info("Ingress 웹 관리 UI 시작됨 (포트 8099)")

        # 캐시가 완전히 비어 있는 최초 실행 시에만 최신 고지서 1회 조회
        if self.storage.count_bills() == 0:
            _LOGGER.info("저장된 고지서가 없어 최초 1회 최신 고지서 조회를 실행합니다.")
            asyncio.create_task(self.run_sync(mode="latest", force=False))
        else:
            _LOGGER.info(
                "기존 캐시(%d개월, 최신 %s)를 즉시 사용합니다. 재시작 시 자동 외부 조회를 수행하지 않습니다.",
                self.storage.count_bills(),
                self.storage.latest_month,
            )

        scheduler_task = asyncio.create_task(self.scheduler_loop())

        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, self._stop_event.set)
            except NotImplementedError:
                pass

        await self._stop_event.wait()
        scheduler_task.cancel()
        await self.client.close()
        if self.mqtt:
            self.mqtt.stop()
        await runner.cleanup()
        _LOGGER.info("Aptree 애드온이 정상 종료되었습니다.")


def main() -> None:
    options = _load_options()
    level_name = str(options.get("log_level", "info")).upper()
    level = getattr(logging, level_name, logging.INFO)

    log_handler = MemoryLogHandler(max_entries=300)
    log_handler.setFormatter(logging.Formatter("%(message)s"))

    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    logging.getLogger().addHandler(log_handler)
    logging.getLogger("aiohttp.access").setLevel(logging.WARNING)

    _LOGGER.info("Aptree 관리비 애드온 v%s 시작", ADDON_VERSION)
    service = AptreeAddonService(options, log_handler)
    asyncio.run(service.start())


if __name__ == "__main__":
    main()
