"""Aptree 애드온 상수 및 엔티티 슬러그 매핑."""

from __future__ import annotations

import re
from datetime import timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from slugify import slugify

ADDON_NAME = "Aptree 관리비"
ADDON_VERSION = "1.0.1"

DEFAULT_COMPLEX_ID = "5423"
DEFAULT_SYNC_INTERVAL_MINUTES = 360
DEFAULT_REQUEST_DELAY_SECONDS = 5
DEFAULT_MQTT_TOPIC_PREFIX = "aptree"

REQUEST_TIMEOUT_SECONDS = 30
REQUEST_JITTER_MAX_SECONDS = 1.5
LATEST_LOOKBACK_MONTHS = 3

try:
    KST = ZoneInfo("Asia/Seoul")
except ZoneInfoNotFoundError:
    KST = timezone(timedelta(hours=9))

# 4대 공과금 (사용량 + 요금 분리 항목)
UTILITIES: dict[str, dict[str, str]] = {
    "전기": {
        "slug": "jeongi",
        "name_ko": "전기",
        "icon_fee": "mdi:flash",
        "icon_value": "mdi:lightning-bolt",
        "default_unit": "k",
    },
    "난방": {
        "slug": "nanbang",
        "name_ko": "난방",
        "icon_fee": "mdi:fire",
        "icon_value": "mdi:radiator",
        "default_unit": "M",
    },
    "온수": {
        "slug": "onsu",
        "name_ko": "온수",
        "icon_fee": "mdi:water-boiler",
        "icon_value": "mdi:water-thermometer",
        "default_unit": "㎥",
    },
    "수도": {
        "slug": "sudo",
        "name_ko": "수도",
        "icon_fee": "mdi:water",
        "icon_value": "mdi:water-outline",
        "default_unit": "㎥",
    },
}

UTILITY_PATTERN = re.compile(r"^(전기|난방|온수|수도)\s*([\d\.]+)\s*(\S+)$")

# 기존 custom_components/aptree(Home Assistant slugify)와 100% 동일한 슬러그 매핑
KNOWN_KO_SLUGS: dict[str, str] = {
    "보안용역비": "boanyongyeogbi",
    "청소비": "ceongsobi",
    "당일부과금합계": "dangilbugwageumhabgye",
    "당월부과금": "dangweolbugwageum",
    "E포인트할인": "epointeuhalin",
    "가로등전기료": "garodeungjeongiryo",
    "가수금": "gasugeum",
    "건물보험료": "geonmulboheomryo",
    "기본공동난방비": "gibongongdongnanbangbi",
    "공동전기료": "gongdongjeongiryo",
    "공동수도료": "gongdongsudoryo",
    "공유부지사용료": "gongyubujisayongryo",
    "관리비소계": "gwanribisogye",
    "하계할인": "hagyehalin",
    "할인합계금액": "halinhabgyegeumaeg",
    "하수도금액": "hasudogeumaeg",
    "입대회운영비": "ibdaehoeunyeongbi",
    "일반관리비": "ilbangwanribi",
    "장기수선충당금": "janggisuseoncungdanggeum",
    "전출세대정산금": "jeonculsedaejeongsangeum",
    "전기복지할인": "jeongibogjihalin",
    "전기대가족할인": "jeongidaegajoghalin",
    "전기료소계": "jeongiryosogye",
    "미납관리비": "minabgwanribi",
    "미납연체료": "minabyeonceryo",
    "납기후금액": "nabgihugeumaeg",
    "납기내금액": "nabginaegeumaeg",
    "필수보장공제": "pilsubojanggongje",
    "생활폐기수수료": "saenghwalpyegisusuryo",
    "산업용전기료": "saneobyongjeongiryo",
    "선관위운영비": "seongwanwiunyeongbi",
    "승강기전기료": "seungganggijeongiryo",
    "승강기유지비": "seungganggiyujibi",
    "소독비": "sodogbi",
    "송주공유지원분": "songjugongyujiweonbun",
    "송주세대지원": "songjusedaejiweon",
    "수도감면": "sudogammyeon",
    "수도료소계": "sudoryosogye",
    "수선유지비": "suseonyujibi",
    "TV방송수신료": "tvbangsongsusinryo",
    "위탁관리수수료": "witaggwanrisusuryo",
    "연체료": "yeonceryo",
}


def slugify_ko(name: str) -> str:
    """한국어 관리비 항목명을 HA 호환 슬러그로 변환한다."""
    clean = re.sub(r"\s+", "", name or "").strip()
    if clean in KNOWN_KO_SLUGS:
        return KNOWN_KO_SLUGS[clean]
    if clean in UTILITIES:
        return UTILITIES[clean]["slug"]
    return slugify(clean, separator="_")


def format_month_label(yyyymm: str) -> str:
    """YYYYMM -> YYYY-MM 형식으로 변환한다."""
    if len(yyyymm) == 6 and yyyymm.isdigit():
        return f"{yyyymm[:4]}-{yyyymm[4:6]}"
    return yyyymm
