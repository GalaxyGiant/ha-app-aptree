"""Aptree 관리비 영구 아카이브 저장소 (/data/cache.json).

특징:
- 한번 조회된 월별 고지서를 영구 보관하여 재부팅/주기 체크 시 중복 조회를 방지한다.
- 원자적 저장(.tmp -> os.replace)으로 파일 손상을 방지한다.
- 연도별 추이(전년 동월 대비), 월별 상세(전월 대비 증감), 신규 고지서 발급 감지를 제공한다.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Any

from .const import KST, UTILITIES, format_month_label

_LOGGER = logging.getLogger(__name__)


def _now_kst_str() -> str:
    return datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S")


def _prev_month(yyyymm: str) -> str:
    year = int(yyyymm[:4])
    month = int(yyyymm[4:6])
    if month == 1:
        return f"{year - 1:04d}12"
    return f"{year:04d}{month - 1:02d}"


class AptreeCacheStorage:
    """월별 관리비 고지서 영구 캐시 관리자."""

    def __init__(self, path: str | Path = "/data/cache.json") -> None:
        self._path = Path(path)
        self._data: dict[str, Any] = {
            "version": 1,
            "latest_month": None,
            "previous_month": None,
            "last_checked_kst": None,
            "last_updated_kst": None,
            "bills": {},
        }

    def load(self) -> None:
        if not self._path.exists():
            _LOGGER.info("캐시 파일 없음 (%s) — 새로 시작합니다.", self._path)
            return
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("bills"), dict):
                self._data.update(raw)
                self._recompute_latest()
                _LOGGER.info(
                    "캐시 로드 완료: %d개월 보관 (최신: %s)",
                    len(self._data["bills"]),
                    self._data.get("latest_month") or "없음",
                )
        except Exception as err:
            _LOGGER.error("캐시 파일 로드 실패 (%s): %s", self._path, err)

    def save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self._path.with_suffix(".json.tmp")
        tmp_path.write_text(
            json.dumps(self._data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(tmp_path, self._path)

    def _recompute_latest(self) -> None:
        months = sorted(self._data["bills"].keys())
        if months:
            self._data["latest_month"] = months[-1]
            self._data["previous_month"] = months[-2] if len(months) >= 2 else None
        else:
            self._data["latest_month"] = None
            self._data["previous_month"] = None

    @property
    def latest_month(self) -> str | None:
        return self._data.get("latest_month")

    @property
    def previous_month(self) -> str | None:
        return self._data.get("previous_month")

    @property
    def last_checked_kst(self) -> str | None:
        return self._data.get("last_checked_kst")

    @property
    def last_updated_kst(self) -> str | None:
        return self._data.get("last_updated_kst")

    def has_bill(self, yyyymm: str) -> bool:
        return yyyymm in self._data["bills"]

    def count_bills(self) -> int:
        return len(self._data["bills"])

    def available_months(self) -> list[str]:
        return sorted(self._data["bills"].keys(), reverse=True)

    def available_years(self) -> list[int]:
        years = {int(m[:4]) for m in self._data["bills"].keys() if len(m) == 6 and m.isdigit()}
        return sorted(years, reverse=True)

    def mark_checked(self) -> None:
        self._data["last_checked_kst"] = _now_kst_str()
        self.save()

    def put_bill(self, yyyymm: str, bill: dict[str, Any]) -> bool:
        """고지서를 저장한다. 기존 latest_month보다 새로운 최신 고지서면 True를 반환한다."""
        prev_latest = self._data.get("latest_month")
        now_str = _now_kst_str()
        stored = dict(bill)
        stored["month"] = yyyymm
        stored["fetched_at_kst"] = now_str
        self._data["bills"][yyyymm] = stored
        self._data["last_updated_kst"] = now_str
        self._data["last_checked_kst"] = now_str
        self._recompute_latest()
        self.save()
        new_latest = self._data.get("latest_month")
        return prev_latest is not None and new_latest is not None and new_latest > prev_latest

    def get_bill(self, yyyymm: str) -> dict[str, Any] | None:
        return self._data["bills"].get(yyyymm)

    def get_latest_bill(self) -> dict[str, Any] | None:
        latest = self.latest_month
        if not latest:
            return None
        return self._data["bills"].get(latest)

    def get_recent_total_history(self, limit: int = 12) -> list[dict[str, Any]]:
        """최근 N개월 당월부과금 히스토리 (오름차순, 대시보드 그래프용)."""
        months = sorted(self._data["bills"].keys())[-limit:]
        result: list[dict[str, Any]] = []
        for m in months:
            bill = self._data["bills"][m]
            result.append(
                {
                    "month": m,
                    "date": format_month_label(m),
                    "total_fee": bill.get("total_fee"),
                }
            )
        return result

    def get_year_summary(self, year: int) -> dict[str, Any]:
        """특정 연도의 1~12월 당월부과금 + 전년 동월 비교 요약."""
        prev_year = year - 1
        months_data: list[dict[str, Any]] = []
        year_total = 0
        year_count = 0
        prev_total = 0
        prev_count = 0

        for m in range(1, 13):
            cur_key = f"{year:04d}{m:02d}"
            prev_key = f"{prev_year:04d}{m:02d}"
            cur_bill = self._data["bills"].get(cur_key)
            prev_bill = self._data["bills"].get(prev_key)
            cur_fee = cur_bill.get("total_fee") if cur_bill else None
            prev_fee = prev_bill.get("total_fee") if prev_bill else None

            if isinstance(cur_fee, int):
                year_total += cur_fee
                year_count += 1
            if isinstance(prev_fee, int):
                prev_total += prev_fee
                prev_count += 1

            months_data.append(
                {
                    "month": m,
                    "yyyymm": cur_key,
                    "label": f"{m}월",
                    "total_fee": cur_fee,
                    "prev_year_fee": prev_fee,
                    "has_data": cur_bill is not None,
                    "utilities": (
                        {
                            slug: {
                                "fee": u.get("fee"),
                                "value": u.get("value"),
                                "unit": u.get("unit"),
                            }
                            for slug, u in cur_bill.get("utilities", {}).items()
                        }
                        if cur_bill
                        else {}
                    ),
                }
            )

        return {
            "year": year,
            "prev_year": prev_year,
            "months": months_data,
            "year_total": year_total,
            "year_avg": round(year_total / year_count) if year_count else None,
            "year_count": year_count,
            "prev_year_total": prev_total,
            "prev_year_avg": round(prev_total / prev_count) if prev_count else None,
            "prev_year_count": prev_count,
        }

    def get_bill_detail(self, yyyymm: str) -> dict[str, Any] | None:
        """특정 연월의 상세 고지서 + 전월 대비 증감 계산."""
        bill = self._data["bills"].get(yyyymm)
        if not bill:
            return None

        prev_key = _prev_month(yyyymm)
        prev_bill = self._data["bills"].get(prev_key)

        prev_total = prev_bill.get("total_fee") if prev_bill else None
        cur_total = bill.get("total_fee")
        total_diff = (
            (cur_total - prev_total)
            if isinstance(cur_total, int) and isinstance(prev_total, int)
            else None
        )

        utilities_detail: list[dict[str, Any]] = []
        for u_name, u_meta in UTILITIES.items():
            slug = u_meta["slug"]
            cur_u = bill.get("utilities", {}).get(slug)
            prev_u = prev_bill.get("utilities", {}).get(slug) if prev_bill else None
            cur_fee = cur_u.get("fee") if cur_u else None
            prev_fee = prev_u.get("fee") if prev_u else None
            diff = (
                (cur_fee - prev_fee)
                if isinstance(cur_fee, int) and isinstance(prev_fee, int)
                else None
            )
            utilities_detail.append(
                {
                    "slug": slug,
                    "name": u_name,
                    "fee": cur_fee,
                    "value": cur_u.get("value") if cur_u else None,
                    "unit": (cur_u.get("unit") if cur_u else u_meta["default_unit"]),
                    "prev_fee": prev_fee,
                    "diff": diff,
                }
            )

        items_detail: list[dict[str, Any]] = []
        seen_slugs: set[str] = set()

        # 원래 고지서 순서를 최대한 보존
        ordered_slugs: list[str] = []
        for entry in bill.get("order", []):
            if entry.startswith("item:"):
                ordered_slugs.append(entry[5:])
        for slug in bill.get("items", {}).keys():
            if slug not in ordered_slugs:
                ordered_slugs.append(slug)

        for slug in ordered_slugs:
            if slug in seen_slugs:
                continue
            item = bill.get("items", {}).get(slug)
            if not item:
                continue
            seen_slugs.add(slug)
            prev_item = prev_bill.get("items", {}).get(slug) if prev_bill else None
            prev_fee = prev_item.get("fee") if prev_item else None
            cur_fee = item.get("fee")
            diff = (
                (cur_fee - prev_fee)
                if isinstance(cur_fee, int) and isinstance(prev_fee, int)
                else None
            )
            items_detail.append(
                {
                    "slug": slug,
                    "name": item.get("name", slug),
                    "fee": cur_fee,
                    "prev_fee": prev_fee,
                    "diff": diff,
                }
            )

        return {
            "month": yyyymm,
            "month_label": format_month_label(yyyymm),
            "prev_month": prev_key if prev_bill else None,
            "fetched_at_kst": bill.get("fetched_at_kst"),
            "total_fee": cur_total,
            "prev_total_fee": prev_total,
            "total_diff": total_diff,
            "utilities": utilities_detail,
            "items": items_detail,
        }

    def get_all_known_item_slugs(self) -> dict[str, str]:
        """아카이브된 모든 고지서에 등장한 항목 slug -> 한글명 맵을 반환한다."""
        result: dict[str, str] = {}
        for bill in self._data["bills"].values():
            for slug, item in bill.get("items", {}).items():
                result[slug] = item.get("name", slug)
        return result
