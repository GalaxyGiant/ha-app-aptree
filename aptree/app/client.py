"""Aptree 비동기 HTTP 클라이언트 및 고지서 HTML 파서.

특징:
- 동기화 시작 시에만 세션을 생성·로그인하고, 완료 후 close()로 연결을 완전히 종료한다.
- 사이트 로딩 부하를 최소화하기 위해 요청 간 지연(request_delay_seconds + 0~1.5s 지터)을 적용한다.
"""

from __future__ import annotations

import asyncio
import logging
import random
import re
from typing import Any

import aiohttp
from bs4 import BeautifulSoup

from .const import (
    DEFAULT_COMPLEX_ID,
    REQUEST_JITTER_MAX_SECONDS,
    REQUEST_TIMEOUT_SECONDS,
    UTILITIES,
    UTILITY_PATTERN,
    slugify_ko,
)

_LOGGER = logging.getLogger(__name__)


def parse_bill_html(html: str, yyyymm: str) -> dict[str, Any] | None:
    """Aptree cac.load_content.php 응답 HTML을 구조화된 고지서 딕셔너리로 파싱한다.

    데이터가 없으면(미발급 월 등) None을 반환한다.
    """
    soup = BeautifulSoup(html, "html.parser")
    rows = soup.select(".tit_area, .detail_area li")
    if not rows:
        return None

    items: dict[str, dict[str, Any]] = {}
    utilities: dict[str, dict[str, Any]] = {}
    raw_order: list[str] = []

    for row in rows:
        name_el = row.select_one(".text")
        fee_el = row.select_one(".fee")
        if not name_el or not fee_el:
            continue

        raw_name = name_el.get_text(strip=True)
        raw_fee = fee_el.get_text(strip=True)
        clean_name = re.sub(r"\s+", "", raw_name)
        fee_str = re.sub(r"[^\d\-]", "", raw_fee)
        if not clean_name or not fee_str or fee_str == "-":
            continue

        try:
            fee_val = int(fee_str)
        except ValueError:
            continue

        match = UTILITY_PATTERN.match(clean_name)
        if match:
            u_name, u_val_str, u_unit = match.groups()
            u_info = UTILITIES[u_name]
            try:
                u_val = float(u_val_str) if u_val_str else 0.0
            except ValueError:
                u_val = 0.0
            utilities[u_info["slug"]] = {
                "name": u_name,
                "slug": u_info["slug"],
                "fee": fee_val,
                "value": u_val,
                "unit": u_unit,
                "raw_name": raw_name,
            }
            if f"utility:{u_info['slug']}" not in raw_order:
                raw_order.append(f"utility:{u_info['slug']}")
        else:
            slug = slugify_ko(clean_name)
            items[slug] = {
                "name": clean_name,
                "slug": slug,
                "fee": fee_val,
            }
            if f"item:{slug}" not in raw_order:
                raw_order.append(f"item:{slug}")

    if not items and not utilities:
        return None

    # 당월부과금 추출 (없으면 납기내금액 -> 당일부과금합계 순 폴백)
    total_fee: int | None = None
    for candidate in ("dangweolbugwageum", "nabginaegeumaeg", "dangilbugwageumhabgye"):
        if candidate in items:
            total_fee = items[candidate]["fee"]
            break

    return {
        "month": yyyymm,
        "total_fee": total_fee,
        "utilities": utilities,
        "items": items,
        "order": raw_order,
    }


class AptreeClient:
    """Aptree 웹사이트 로그인 및 월별 관리비 고지서 조회 클라이언트."""

    def __init__(
        self,
        username: str,
        password: str,
        complex_id: str = DEFAULT_COMPLEX_ID,
        request_delay_seconds: int = 5,
    ) -> None:
        self._username = username
        self._password = password
        self._complex_id = str(complex_id or DEFAULT_COMPLEX_ID).strip()
        self._base_url = f"https://aptree.co.kr/home/user/{self._complex_id}"
        self._delay = max(2, int(request_delay_seconds))
        self._session: aiohttp.ClientSession | None = None
        self._logged_in = False
        self._has_requested = False

    def _ensure_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            timeout = aiohttp.ClientTimeout(total=REQUEST_TIMEOUT_SECONDS)
            headers = {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0.0.0 Safari/537.36"
                ),
                "Referer": f"{self._base_url}/",
            }
            self._session = aiohttp.ClientSession(timeout=timeout, headers=headers)
            self._logged_in = False
            self._has_requested = False
        return self._session

    async def _throttle(self) -> None:
        """이전 요청이 있었으면 서버 부하 방지를 위해 지연 + 지터를 적용한다."""
        if not self._has_requested:
            self._has_requested = True
            return
        wait = self._delay + random.uniform(0.0, REQUEST_JITTER_MAX_SECONDS)
        _LOGGER.debug("요청 간 대기: %.2f초", wait)
        await asyncio.sleep(wait)

    async def login(self) -> bool:
        """Aptree에 로그인한다."""
        session = self._ensure_session()
        if self._logged_in:
            return True

        login_url = f"{self._base_url}/member/login.php"
        payload = {
            "login_id": self._username,
            "login_pw": self._password,
            "width": "2560",
            "height": "1440",
        }
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "Referer": f"{self._base_url}/member/login.php",
        }

        _LOGGER.info("Aptree 로그인 시도 (단지 코드: %s)", self._complex_id)
        try:
            async with session.post(login_url, data=payload, headers=headers) as resp:
                text = await resp.text()
                if resp.status == 200 and "alert" not in text:
                    self._logged_in = True
                    self._has_requested = True
                    _LOGGER.info("Aptree 로그인 성공")
                    return True
                _LOGGER.error("Aptree 로그인 실패 (HTTP %s)", resp.status)
                return False
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            _LOGGER.error("Aptree 로그인 중 네트워크 오류: %s", err)
            return False

    async def fetch_bill(self, yyyymm: str) -> dict[str, Any] | None:
        """특정 연월(YYYYMM)의 관리비 고지서를 조회·파싱한다.

        고지서가 아직 발급되지 않았거나 데이터가 없으면 None을 반환한다.
        """
        if not self._logged_in:
            ok = await self.login()
            if not ok:
                raise RuntimeError("Aptree 로그인에 실패했습니다. 아이디/비밀번호/단지코드를 확인하세요.")

        await self._throttle()

        session = self._ensure_session()
        url = f"{self._base_url}/lib/cac.load_content.php"
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "X-Requested-With": "XMLHttpRequest",
            "Referer": f"{self._base_url}/",
        }

        _LOGGER.info("Aptree 고지서 조회 요청: %s", yyyymm)
        try:
            async with session.post(url, data={"date": yyyymm}, headers=headers) as resp:
                if resp.status != 200:
                    _LOGGER.warning("Aptree 고지서 조회 HTTP %s (%s)", resp.status, yyyymm)
                    return None
                html = await resp.text()
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            _LOGGER.error("Aptree 고지서 조회 오류 (%s): %s", yyyymm, err)
            raise

        bill = parse_bill_html(html, yyyymm)
        if bill is None:
            _LOGGER.info("Aptree %s 고지서 없음 (미발급 또는 데이터 없음)", yyyymm)
            return None

        _LOGGER.info(
            "Aptree %s 고지서 파싱 완료 (당월부과금: %s원, 항목 %d개 + 공과금 %d개)",
            yyyymm,
            f"{bill['total_fee']:,}" if bill["total_fee"] is not None else "-",
            len(bill["items"]),
            len(bill["utilities"]),
        )
        return bill

    async def close(self) -> None:
        """HTTP 세션을 완전히 종료하고 로그인 상태를 초기화한다."""
        self._logged_in = False
        self._has_requested = False
        if self._session is not None and not self._session.closed:
            await self._session.close()
            _LOGGER.debug("Aptree HTTP 세션 종료 완료")
        self._session = None
