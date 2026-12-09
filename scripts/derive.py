#!/usr/bin/env python3
"""derive.py — 축제레이더(Festival Radar) 스냅샷 파생 단계.

입력:  scripts/fetch.py 가 만든 data/fetched.json
       (또는 --sample 이면 data/sample/*.json)
출력: data/snapshot.json — PWA가 읽는 정적 스냅샷 (목표 200~400KB)

하는 일:
  1. 법정동 5자리 <-> 관광공사 코드 보정 (data/regions.json)
  2. 좌표 -> 기상청 격자 변환 (LCC, 기상청 공식 변환식)
  3. 집중률 조인 (좌표 최근접 3km -> 시군구 평균, matchLevel 기록)
  4. 자체 점수 산출 (별도 필드 score / scoreNote, 미세먼지 항은 MVP 범위 밖이라 0)

공공데이터 원본 수치는 그대로 두고, 우리 점수만 별도 필드로 표기한다.
이 파일은 표준 라이브러리만 쓴다 (urllib/json/math). API 키를 읽지 않는다.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from datetime import date, datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))

# ---------------------------------------------------------------------------
# 기상청 격자 변환 (Lambert Conformal Conic, 기상청 단기예보 활용가이드 공식)
# 상수는 기상청 고시값. 바꾸지 않는다.
# ---------------------------------------------------------------------------
_RE = 6371.00877      # 지구 반경 (km)
_GRID = 5.0           # 격자 간격 (km)
_SLAT1 = 30.0         # 표준위도 1
_SLAT2 = 60.0         # 표준위도 2
_OLON = 126.0         # 기준 경도
_OLAT = 38.0          # 기준 위도
_XO = 43              # 기준점 격자 X
_YO = 136             # 기준점 격자 Y
_NX_MAX = 149         # 격자 범위 (가이드: 149열 x 253행)
_NY_MAX = 253

# 기상청 활용가이드 격자·위경도 표에서 가져온 검증점 (좌표, 기대 격자).
# 출처: 기상청 단기예보 활용가이드 (기상청41_단기예보 조회서비스 오픈API활용가이드).
REFERENCE_POINTS = [
    ((37.5635694, 126.9800083), (60, 127), "서울"),
    ((35.1770194, 129.0769528), (98, 76), "부산"),
    ((37.8826917, 127.7319750), (73, 134), "강원"),
    ((33.4856944, 126.5003333), (52, 38), "제주"),
]

# 경계값 점검용 좌표 (가이드 표에 없는 지점 — 식으로만 계산하고
# "공식 표 대조"가 아니라 "범위·구분"만 검증한다).
BOUNDARY_POINTS = [
    (37.50, 130.8667, "울릉도"),        # 울릉군 울릉읍 (위키백과 좌표)
    (37.2408, 131.8694, "독도(동도)"),  # 동도 37°14'26.8"N 131°52'10.4"E
    (33.4996, 126.5312, "제주시청"),    # 제주 시내 별도 지점 (52,38 지점과 다름)
]


def latlon_to_grid(lat: float, lon: float) -> tuple[int, int]:
    """WGS84 위경도 -> 기상청 격자 (nx, ny)."""
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        raise ValueError(f"latitude/longitude out of range: lat={lat}, lon={lon}")
    degrad = math.pi / 180.0
    re = _RE / _GRID
    slat1 = _SLAT1 * degrad
    slat2 = _SLAT2 * degrad
    olon = _OLON * degrad
    olat = _OLAT * degrad
    sn = math.tan(math.pi * 0.25 + slat2 * 0.5) / math.tan(math.pi * 0.25 + slat1 * 0.5)
    sn = math.log(math.cos(slat1) / math.cos(slat2)) / math.log(sn)
    sf = math.tan(math.pi * 0.25 + slat1 * 0.5)
    sf = math.pow(sf, sn) * math.cos(slat1) / sn
    ro = math.tan(math.pi * 0.25 + olat * 0.5)
    ro = re * sf / math.pow(ro, sn)
    ra = math.tan(math.pi * 0.25 + lat * degrad * 0.5)
    ra = re * sf / math.pow(ra, sn)
    theta = lon * degrad - olon
    if theta > math.pi:
        theta -= 2.0 * math.pi
    if theta < -math.pi:
        theta += 2.0 * math.pi
    theta *= sn
    x = math.floor(ra * math.sin(theta) + _XO + 0.5)
    y = math.floor(ro - ra * math.cos(theta) + _YO + 0.5)
    return int(x), int(y)


def grid_in_range(nx: int, ny: int) -> bool:
    """격자가 기상청 격자 범위(149 x 253) 안에 있는지."""
    return 1 <= nx <= _NX_MAX and 1 <= ny <= _NY_MAX


# ---------------------------------------------------------------------------
# 거리 · 점수
# ---------------------------------------------------------------------------
def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """두 위경도 지점 사이 대권 거리 (km)."""
    r = 6371.00877
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) ** 2
         + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2))
         * math.sin(dlon / 2) ** 2)
    return 2 * r * math.asin(math.sqrt(a))


def congestion_multiplier(cnctr_rate: float | None) -> float | None:
    """집중률(0~100 상대값) -> 혼잡배수.

    AIorSI 자체 정의: 집중률 50을 평상시 1.0배로 본다.
    (집중률은 가장 붐비는 시기를 100으로 본 상대값이라, 절대 기준이 없다.
    50 = 중간값. 배수 1.5 이상(집중률 75 이상)이면 탈락.)
    """
    if cnctr_rate is None:
        return None
    return round(cnctr_rate / 50.0, 2)


FORECAST_PENDING_LABEL = "예보 전"


def compute_score(pop: float | None, multiplier: float | None,
                  distance_km: float | None = None) -> tuple[float, str]:
    """자체 점수식 (별도 필드 score).

    score = 100 - 0.6*강수확률 - 40*max(0, 혼잡배수-1) - 0.1*이동km
    미세먼지 항은 이번 MVP 범위 밖이라 0으로 두고 "미포함"을 명시한다.
    빌드 시점에는 사용자 위치가 없어 이동km 항은 0이다 (PWA에서 위치 공유 시
    클라이언트에서 다시 계산한다).

    강수확률이 없으면(pop is None) 점수를 매기지 않고 0점·"예보 전"으로 둔다.
    (2026-12-09 종봉님 확정. 0% 강수로 계산하면 맑은 날처럼 보이는 오해가 생긴다.
     월~수요일에는 다가오는 주말이 단기예보 범위 밖이라 이 경우가 흔하다.)
    """
    if pop is None:
        return 0.0, f"{FORECAST_PENDING_LABEL} — 기상청 단기예보 범위 밖(0점 처리, 강수확률 미확인)"
    pop_v = pop
    mult_v = multiplier if multiplier is not None else 1.0
    dist_v = distance_km if distance_km is not None else 0.0
    pop_term = 0.6 * pop_v
    crowd_term = 40.0 * max(0.0, mult_v - 1.0)
    dist_term = 0.1 * dist_v
    score = 100.0 - pop_term - crowd_term - dist_term
    score = max(0.0, min(100.0, score))
    note = (f"100 - 0.6*{pop_v:g}(강수확률) - 40*max(0, {mult_v:g}-1)(혼잡배수)"
            f" - 0.1*{dist_v:g}(이동km) - 0(미세먼지, MVP 미포함)")
    if multiplier is None:
        note += " [집중률 없음 -> 배수 1.0으로 계산]"
    return round(score, 1), note


# ---------------------------------------------------------------------------
# 주말 계산 · 날짜
# ---------------------------------------------------------------------------
def next_weekend(base: date) -> tuple[date, date]:
    """기준일 기준 "이번 주말" (토, 일).

    토요일이면 오늘이 토요일, 일요일이면 오늘이 일요일(단일일)로 본다.
    """
    wd = base.weekday()  # Mon=0 .. Sun=6
    if wd == 5:  # Saturday
        return base, base + timedelta(days=1)
    if wd == 6:  # Sunday
        return base, base
    days_to_sat = (5 - wd) % 7
    sat = base + timedelta(days=days_to_sat)
    return sat, sat + timedelta(days=1)


def _parse_yyyymmdd(s: str) -> date | None:
    try:
        return datetime.strptime(s, "%Y%m%d").date()
    except (ValueError, TypeError):
        return None


# ---------------------------------------------------------------------------
# 법정동 보정표 (data/regions.json)
# ---------------------------------------------------------------------------
def load_regions(path: str) -> dict:
    """보정표 로드. 없으면 빈 표 (경고만 하고 계속)."""
    if not os.path.exists(path):
        print(f"[derive] WARN: regions table not found: {path}", file=sys.stderr)
        return {"area": {}, "sigungu": {}}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def correct_sigungu(regions: dict, areacode: str | int, sigungucode: str | int,
                    ) -> str | None:
    """관광공사 지역코드 -> 법정동 5자리 (시도 2자리 + 시군구 3자리).

    ldongCode2가 시군구를 3자리로 주는 경우가 있어 시도 코드를 앞에 붙인다.
    표에 없으면 None (집중률 조인은 시군구 평균/없음으로 떨어진다).
    """
    table = regions.get("sigungu", {})
    key = f"{areacode}:{sigungucode}"
    if key in table:
        return str(table[key])
    area_table = regions.get("area", {})
    if str(areacode) in area_table:
        # 시도 코드는 알지만 시군구 코드를 모르면 5자리를 만들 수 없다.
        return None
    return None


def lodong_code5(regn_cd, signgu_cd) -> str | None:
    """법정동 시도(2자리) + 시군구(3자리) -> 법정동 5자리.

    lDongSignguCd는 보통 시도 접두어가 빠진 3자리(예: 140)이고, 드물게
    5자리 전체(예: 11140)로 온다. 둘 다 받는다. 형식이 다르면 None.
    """
    regn = str(regn_cd).strip() if regn_cd is not None else ""
    signgu = str(signgu_cd).strip() if signgu_cd is not None else ""
    if len(regn) != 2 or not regn.isdigit() or not signgu.isdigit():
        return None
    if len(signgu) == 3:
        return f"{regn}{signgu}"
    if len(signgu) == 5 and signgu.startswith(regn):
        return signgu
    return None


def resolve_code5(regions: dict, festival: dict) -> str | None:
    """축제 1건 -> 법정동 5자리 (집중률 조인 키).

    ① 관광공사 구 지역코드(areacode/sigungucode) + 보정표를 먼저 본다 (기존 경로).
    ② 없으면(또는 보정표에 없으면) 법정동 코드(lDongRegnCd/lDongSignguCd)를 쓴다.
    2026-01-12 부터 searchFestival2 응답에서 areacode/sigungucode가 빠지고
    lDong* 로 대체됐다 (공공데이터포털 변경 안내). 이 폴백이 없으면 지역(시군구)
    집중률 조인이 0건이 된다.
    """
    code5 = correct_sigungu(regions, festival.get("areacode"), festival.get("sigungucode"))
    if code5:
        return code5
    return lodong_code5(festival.get("lDongRegnCd"), festival.get("lDongSignguCd"))


def region_name_from_addr(addr: str) -> str:
    """주소 문자열 -> 표시용 시군구명 (예: "강원특별자치도 강릉시 성남동 109-1" -> "강원특별자치도 강릉시").

    areacode/sigungucode가 응답에서 빠진 뒤(2026-01-12 KorService2 변경) 보정표로는
    지역명을 만들 수 없어 addr1 앞부분을 쓴다. 시군구까지 쓰되, 세종처럼 시도가
    곧 시군구인 경우는 한 토큰만 쓴다. 판별이 안 되면 시도명만 돌려준다.
    """
    tokens = str(addr or "").split()
    if not tokens:
        return ""
    sido = tokens[0]
    if len(tokens) < 2:
        return sido
    second = tokens[1]
    # "강릉시"·"평창군"·"종로구"처럼 시군구로 끝나는 두 번째 토큰만 붙인다.
    if second.endswith(("시", "군", "구")) and not second.endswith(("특별시", "광역시")):
        return f"{sido} {second}"
    return sido


def resolve_region_name(regions: dict, festival: dict) -> str:
    """축제 1건 -> 지역 표시명. ① 보정표(areacode:sigungucode) ② 시도명 ③ addr1 파싱."""
    region_key = f"{festival.get('areacode')}:{festival.get('sigungucode')}"
    name = (regions.get("sigunguNames", {}).get(region_key)
            or regions.get("areaNames", {}).get(str(festival.get("areacode")), ""))
    if name:
        return name
    return region_name_from_addr(str(festival.get("addr1") or festival.get("addr2") or ""))


# ---------------------------------------------------------------------------
# 스냅샷 빌드
# ---------------------------------------------------------------------------
INDOOR_KEYWORDS = [
    "실내", "전시", "박물관", "미술관", "공연", "콘서트", "영화",
    "체험관", "아쿠아리움", "과학관", "도서관", "갤러리", "뮤지컬", "연극",
]

RAIN_DROP_POP = 70      # 강수확률 70% 이상이면 탈락 (실내 제외)
CROWD_DROP_MULT = 1.5   # 혼잡배수 1.5 이상이면 탈락


def is_indoor(title: str, intro: str = "") -> bool:
    text = f"{title} {intro}"
    return any(k in text for k in INDOOR_KEYWORDS)


def build_snapshot(fetched: dict, regions: dict, base_date: date) -> dict:
    """fetched 중간 데이터 -> 스냅샷 JSON."""
    sat, sun = next_weekend(base_date)
    sat_s, sun_s = sat.strftime("%Y%m%d"), sun.strftime("%Y%m%d")

    weather = fetched.get("weather", {})          # "nx,ny" -> {"days": {yyyymmdd: {...}}}
    concentration = fetched.get("concentration", {})  # "5자리코드" -> {"spots": [...], "avg": {...}}
    mode = fetched.get("mode", "live")

    festivals_out = []
    dropped = {"rain": 0, "crowd": 0, "other": 0}
    total = 0
    pending = 0  # 강수확률이 없어 "예보 전"(0점)으로 남긴 축제 수

    for f in fetched.get("festivals", []):
        start = _parse_yyyymmdd(str(f.get("eventstartdate", "")))
        end = _parse_yyyymmdd(str(f.get("eventenddate", "")))
        if not start or not end:
            dropped["other"] += 1
            continue
        # 이번 주말과 겹치는 축제만
        if end < sat or start > sun:
            continue
        total += 1

        try:
            lat = float(f["mapy"])
            lon = float(f["mapx"])
        except (KeyError, TypeError, ValueError):
            dropped["other"] += 1
            continue
        try:
            nx, ny = latlon_to_grid(lat, lon)
        except ValueError:
            dropped["other"] += 1
            continue
        in_range = grid_in_range(nx, ny)

        # 날씨: 주말 양일 중 더 나쁜 쪽(강수확률 최대)을 대표값으로
        wkey = f"{nx},{ny}"
        wdays = weather.get(wkey, {}).get("days", {}) if in_range else {}
        pops, pcps, tmps, wsds = [], [], [], []
        for d in (sat_s, sun_s):
            day = wdays.get(d)
            if not day:
                continue
            if day.get("pop") is not None:
                pops.append(float(day["pop"]))
            if day.get("pcp"):
                pcps.append(str(day["pcp"]))
            if day.get("tmp") is not None:
                tmps.append(float(day["tmp"]))
            if day.get("wsd") is not None:
                wsds.append(float(day["wsd"]))
        pop = max(pops) if pops else None
        weather_out = {
            "pop": pop,
            "pcp": pcps[0] if pcps else None,
            "tmp": max(tmps) if tmps else None,
            "wsd": max(wsds) if wsds else None,
            "grid": {"nx": nx, "ny": ny, "inRange": in_range},
        }

        # 집중률 조인: ① 좌표 최근접(3km) ② 시군구 평균
        code5 = resolve_code5(regions, f)
        conc = concentration.get(code5) if code5 else None
        rate = None
        match_level = "none"
        if conc:
            # ① 좌표 최근접 스팟 (3km 이내)
            best = None
            for spot in conc.get("spots", []):
                try:
                    d = haversine_km(lat, lon, float(spot["lat"]), float(spot["lon"]))
                except (KeyError, TypeError, ValueError):
                    continue
                if d <= 3.0 and (best is None or d < best[0]):
                    best = (d, spot)
            weekend_rates = []
            if best is not None:
                match_level = "near"
                for d in (sat_s, sun_s):
                    r = best[1].get("rates", {}).get(d)
                    if r is not None:
                        weekend_rates.append(float(r))
            else:
                # ② 시군구 평균
                match_level = "sigungu"
                avg = conc.get("avg", {})
                for d in (sat_s, sun_s):
                    r = avg.get(d)
                    if r is not None:
                        weekend_rates.append(float(r))
            if weekend_rates:
                rate = max(weekend_rates)
        multiplier = congestion_multiplier(rate)

        indoor = is_indoor(str(f.get("title", "")), str(f.get("usetimefestival", "")))
        score, score_note = compute_score(pop, multiplier, distance_km=None)

        # 지역 표시명: 보정표 → 시도명 → addr1 파싱 (areacode가 빠진 응답 대응)
        region_name = resolve_region_name(regions, f)

        # 탈락 판정
        drop_reason = None
        if pop is not None and pop >= RAIN_DROP_POP and not indoor:
            drop_reason = "rain"
        elif multiplier is not None and multiplier >= CROWD_DROP_MULT:
            drop_reason = "crowd"
        if drop_reason:
            dropped[drop_reason] += 1
            continue

        festivals_out.append({
            "id": str(f.get("contentid", "")),
            "title": f.get("title", ""),
            "startDate": f.get("eventstartdate", ""),
            "endDate": f.get("eventenddate", ""),
            "addr": f.get("addr1", ""),
            "region": region_name,
            "areaCode": str(f.get("areacode", "")),
            "sigunguCode": str(f.get("sigungucode", "")),
            "lat": lat,
            "lon": lon,
            "image": f.get("firstimage", ""),
            "place": f.get("eventplace", ""),
            "fee": f.get("usetimefestival", ""),
            "homepage": f.get("homepage", ""),
            "tel": f.get("tel", ""),
            "indoor": indoor,
            "weather": weather_out,
            "congestion": {
                "rate": rate,
                "multiplier": multiplier,
                "matchLevel": match_level,
                "note": "한국관광공사 예측" if rate is not None else "집중률 예측 없음",
            },
            "score": score,
            "scoreNote": score_note,
            "forecastPending": pop is None,
            "pm10Included": False,
        })
        if pop is None:
            pending += 1

    festivals_out.sort(key=lambda x: (-x["score"], x["title"]))

    return {
        "generatedAt": datetime.now(KST).isoformat(timespec="seconds"),
        "baseDate": base_date.strftime("%Y-%m-%d"),
        "weekend": {"sat": sat.isoformat(), "sun": sun.isoformat()},
        "isSample": mode == "sample",
        "total": total,
        "passed": len(festivals_out),
        "pending": pending,
        "dropped": dropped,
        "festivals": festivals_out,
        "sources": {
            "festival": "한국관광공사 국문 관광정보 서비스_GW (15101578) — 공공누리 1유형",
            "weather": "기상청 단기예보 조회서비스 (15084084) — 공공누리 1유형",
            "concentration": "한국관광공사 관광지 집중률 방문자 추이 예측 정보 (15128555) — 공공누리 1유형, 예측값",
            "scoreNote": "자체 점수는 AIorSI 자체 산출 (미세먼지 미포함)",
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="축제레이더 스냅샷 파생")
    ap.add_argument("--sample", action="store_true",
                    help="data/sample/*.json 으로 스냅샷 생성 (키 불필요)")
    ap.add_argument("--in", dest="in_path", default="data/fetched.json",
                    help="fetch.py 중간 데이터 (기본 data/fetched.json)")
    ap.add_argument("--out", dest="out_path", default="data/snapshot.json",
                    help="출력 스냅샷 (기본 data/snapshot.json)")
    ap.add_argument("--regions", default="data/regions.json",
                    help="법정동 보정표 (기본 data/regions.json)")
    ap.add_argument("--base-date", default=None,
                    help="기준일 YYYY-MM-DD (기본: 오늘 KST)")
    args = ap.parse_args()

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    os.chdir(root)

    if args.base_date:
        base_date = datetime.strptime(args.base_date, "%Y-%m-%d").date()
    else:
        base_date = datetime.now(KST).date()

    if args.sample:
        fetched = {"mode": "sample", "festivals": [], "weather": {}, "concentration": {}}
        for name in ("festivals", "weather", "concentration"):
            path = os.path.join("data", "sample", f"{name}.json")
            if os.path.exists(path):
                with open(path, encoding="utf-8") as fh:
                    fetched[name] = json.load(fh)
            else:
                print(f"[derive] WARN: sample file missing: {path}", file=sys.stderr)
    else:
        with open(args.in_path, encoding="utf-8") as fh:
            fetched = json.load(fh)

    regions = load_regions(args.regions)
    snapshot = build_snapshot(fetched, regions, base_date)

    os.makedirs(os.path.dirname(args.out_path) or ".", exist_ok=True)
    with open(args.out_path, "w", encoding="utf-8") as fh:
        json.dump(snapshot, fh, ensure_ascii=False, indent=2)
    size_kb = os.path.getsize(args.out_path) / 1024
    sat, sun = snapshot["weekend"]["sat"], snapshot["weekend"]["sun"]
    print(f"[derive] weekend {sat} ~ {sun} | total {snapshot['total']} "
          f"| passed {snapshot['passed']} | pending {snapshot['pending']} "
          f"| dropped {snapshot['dropped']} "
          f"| sample={snapshot['isSample']} | {args.out_path} {size_kb:.1f}KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
