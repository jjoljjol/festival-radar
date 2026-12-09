#!/usr/bin/env python3
"""축제 스냅샷 수집(fetch): 공공 API 3종 -> data/raw/ 원본 캐시.

Usage:
    DATA_GO_KR_KEY=<키> python scripts/fetch.py
    python scripts/fetch.py --date 20261209   # 기준일 지정 (기본: 오늘 KST)
    python scripts/fetch.py --dry-run         # 호출 계획만 출력, API 호출 없음

동작:
- `DATA_GO_KR_KEY` 환경변수가 없으면 아무것도 호출하지 않고 경고만 남긴 뒤
  종료 코드 0으로 끝낸다. 이후 derive.py가 샘플 데이터로 폴백한다.
  (키 값은 절대 로그·파일에 남기지 않는다. 이름만 확인한다.)
- API 호출이 실패해도 종료 코드 0으로 끝낸다. 직전 스냅샷(data/raw/)을
  유지하고 경고 로그를 남기는 것이 명세다. derive.py는 남은 원본으로
  파생하고, 원본이 없으면 샘플로 폴백한다.
- 성공한 응답만 data/raw/*.json으로 저장한다. data/raw/는 .gitignore로
  레포 커밋에서 제외된다.

API (전부 공공누리 1유형 = 출처표시, 상업 이용 가능):
1. 한국관광공사 KorService2 (data.go.kr 15101578)
   GET https://apis.data.go.kr/B551011/KorService2/searchFestival2
   params: serviceKey, numOfRows, pageNo, MobileOS, MobileApp,
           _type=json, eventStartDate, eventEndDate
   -> 행사정보(향후 3개월). 확인: 포털 문서 + 2026-12-09 웹 검색.
2. 기상청 단기예보 (data.go.kr 15084084)
   GET https://apis.data.go.kr/1360000/VilageFcstInfoService_2.0/getVilageFcst
   params: serviceKey, numOfRows, pageNo, dataType=JSON,
           base_date, base_time, nx, ny
   발표시각 02/05/08/11/14/17/20/23 KST, 최대 글피(+3일)까지.
   -> 격자별 TMP/POP/PCP/WSD. 확인: 포털 문서 + 2026-12-09 웹 검색.
3. 한국관광공사 관광지 집중률 (data.go.kr 15128555)
   오퍼레이션 `tatsCnctrRatedList`, params: serviceKey, numOfRows, pageNo,
   areaCd, signguCd(법정동 5자리), baseYmd
   -> 관광지별 향후 30일 집중률 예측(cnctrRate, 가장 붐비는 날=100 상대값).
   미검증: 오퍼레이션명·요청 URL 기본 경로는 브리프 명세 기준.
   포털 활용 매뉴얼 v4.1의 "요청 URL"로 키 발급 시 최종 확정해야 한다.
   기본 경로는 환경변수 CONGESTION_BASE_URL로 바꿀 수 있다.
   확인된 사실(포털 페이지 2026-12-09): KT 이동통신 데이터 기반,
   2018년 이후 패턴 머신러닝 예측, 개발계정 일 1,000회.

주의: 개발계정 한도 일 1,000회 — 브라우저가 아니라 빌드 타임에만 호출한다.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"

KOR_BASE = "https://apis.data.go.kr/B551011/KorService2"
KMA_BASE = "https://apis.data.go.kr/1360000/VilageFcstInfoService_2.0"
# 집중률 API 기본 경로 — 미검증. 포털 활용 매뉴얼 v4.1 요청 URL로 확정 필요.
CONGESTION_BASE = os.environ.get(
    "CONGESTION_BASE_URL",
    "https://apis.data.go.kr/B551011/TatsCnctrRatedList",
)

MOBILE_OS = "ETC"
MOBILE_APP = "FestivalRadar"
KMA_BASE_TIMES = ["0200", "0500", "0800", "1100",
                  "1400", "1700", "2000", "2300"]
WINDOW_MONTHS = 3
MAX_RETRIES = 2
TIMEOUT_S = 30

KST = timezone(timedelta(hours=9))


def log(msg: str) -> None:
    print(f"[fetch] {msg}", flush=True)


def warn(msg: str) -> None:
    print(f"[fetch] 경고: {msg}", file=sys.stderr, flush=True)


def get_json(url: str, params: dict, key: str) -> dict | None:
    """data.go.kr GET. 실패하면 None (재시도 2회). 키 값은 로그에 남기지 않는다."""
    query = {"serviceKey": key, **params}
    full = url + "?" + urllib.parse.urlencode(query)
    last_err = None
    for attempt in range(1 + MAX_RETRIES):
        try:
            req = urllib.request.Request(full, headers={"User-Agent": "FestivalRadar/1.0"})
            with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            last_err = e
            warn(f"호출 실패 ({attempt + 1}/{1 + MAX_RETRIES}): {url} — {e}")
            time.sleep(2 * attempt)
    warn(f"포기: {url} — {last_err}")
    return None


def items_of(payload: dict | None) -> list:
    """data.go.kr 응답 envelope -> item 리스트. 빈 응답은 [] ."""
    if not payload:
        return []
    try:
        body = payload["response"]["body"]
    except (KeyError, TypeError):
        return []
    items = body.get("items")
    if isinstance(items, dict):
        item = items.get("item")
        if isinstance(item, list):
            return item
        if isinstance(item, dict):
            return [item]
        return []
    if isinstance(items, list):
        return items
    return []


def fetch_festivals(key: str, base: date) -> list[dict] | None:
    start = base.strftime("%Y%m%d")
    end = (base + timedelta(days=30 * WINDOW_MONTHS)).strftime("%Y%m%d")
    rows: list[dict] = []
    page = 1
    while True:
        payload = get_json(f"{KOR_BASE}/searchFestival2", {
            "numOfRows": 1000, "pageNo": page,
            "MobileOS": MOBILE_OS, "MobileApp": MOBILE_APP,
            "_type": "json", "eventStartDate": start, "eventEndDate": end,
            "arrange": "C",
        }, key)
        batch = items_of(payload)
        if not batch:
            break
        rows.extend(batch)
        total = 0
        try:
            total = int(payload["response"]["body"].get("totalCount") or 0)
        except (KeyError, TypeError, ValueError):
            total = 0
        if total and len(rows) >= total:
            break
        if len(batch) < 1000:
            break
        page += 1
        if page > 10:  # 안전장치: 10,000건 상한
            break
    log(f"축제 {len(rows)}건 수집 ({start}~{end})")
    return rows


def latest_kma_base(now: datetime) -> tuple[str, str]:
    """현재 KST 기준 가장 최근 단기예보 발표시각 (base_date, base_time)."""
    today = now.strftime("%Y%m%d")
    hhmm = now.strftime("%H%M")
    past = [t for t in KMA_BASE_TIMES if t <= hhmm]
    if past:
        return today, past[-1]
    yesterday = (now - timedelta(days=1)).strftime("%Y%m%d")
    return yesterday, "2300"


def fetch_weather(key: str, grids: set[tuple[int, int]], now: datetime) -> list[dict] | None:
    base_date, base_time = latest_kma_base(now)
    rows: list[dict] = []
    for nx, ny in sorted(grids):
        payload = get_json(f"{KMA_BASE}/getVilageFcst", {
            "numOfRows": 1000, "pageNo": 1, "dataType": "JSON",
            "base_date": base_date, "base_time": base_time,
            "nx": nx, "ny": ny,
        }, key)
        for item in items_of(payload):
            if item.get("category") in ("TMP", "POP", "PCP", "WSD"):
                rows.append({
                    "nx": nx, "ny": ny,
                    "date": str(item.get("fcstDate")),
                    "time": str(item.get("fcstTime")),
                    "category": item.get("category"),
                    "value": item.get("fcstValue"),
                })
    # POP만 날짜별 최대값 형태로 정규화한다.
    pop_rows: list[dict] = []
    seen: dict[tuple[int, int, str], float] = {}
    for r in rows:
        if r["category"] != "POP":
            continue
        k = (r["nx"], r["ny"], r["date"])
        try:
            v = float(r["value"])
        except (TypeError, ValueError):
            continue
        seen[k] = max(v, seen.get(k, v))
    for (nx, ny, d), v in sorted(seen.items()):
        pop_rows.append({"nx": nx, "ny": ny, "date": d, "pop": v})
    log(f"예보 {len(grids)}개 격자, POP {len(pop_rows)}행 수집 "
        f"(발표 {base_date} {base_time} KST)")
    return pop_rows


def fetch_congestion(key: str, lawds: set[str], base: date) -> list[dict] | None:
    """시군구별 집중률. 관광지 단위 응답이면 그대로, 시군구 평균이면 lawd 기준."""
    rows: list[dict] = []
    base_ymd = base.strftime("%Y%m%d")
    for lawd in sorted(lawds):
        payload = get_json(CONGESTION_BASE + "/tatsCnctrRatedList", {
            "numOfRows": 1000, "pageNo": 1, "type": "json",
            "areaCd": lawd[:2], "signguCd": lawd, "baseYmd": base_ymd,
        }, key)
        for item in items_of(payload):
            rates = {}
            for d in range(30):
                day = (base + timedelta(days=d)).strftime("%Y%m%d")
                v = item.get(f"cnctrRate{day}") or item.get("cnctrRate")
                if v is not None:
                    try:
                        rates[day] = float(v)
                    except (TypeError, ValueError):
                        pass
            if rates:
                rows.append({
                    "lawd": lawd,
                    "spot": item.get("cnctrNm") or item.get("spotNm"),
                    "lat": item.get("lat") or item.get("mapY"),
                    "lon": item.get("lon") or item.get("mapX"),
                    "rates": rates,
                })
    log(f"집중률 {len(lawds)}개 시군구, {len(rows)}행 수집")
    return rows


def save(name: str, data) -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    path = RAW / name
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")
    log(f"저장: {path} ({len(data) if isinstance(data, list) else 'object'})")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="축제 스냅샷 수집")
    parser.add_argument("--date", default=None, help="기준일 YYYYMMDD (기본: 오늘 KST)")
    parser.add_argument("--dry-run", action="store_true",
                        help="호출 계획만 출력하고 API를 호출하지 않는다")
    args = parser.parse_args(argv)

    if args.date:
        base = datetime.strptime(args.date, "%Y%m%d").date()
    else:
        base = datetime.now(KST).date()

    if args.dry_run:
        end = base + timedelta(days=30 * WINDOW_MONTHS)
        log(f"[dry-run] 계획: 기준일 {base.strftime('%Y%m%d')}")
        log(f"[dry-run] 1) KorService2 searchFestival2 "
            f"eventStartDate={base.strftime('%Y%m%d')} "
            f"eventEndDate={end.strftime('%Y%m%d')} (향후 3개월)")
        log("[dry-run] 2) getVilageFcst: 축제 격자별 단기예보 "
            "(발표시각 02/05/08/11/14/17/20/23 KST 중 최근 것)")
        log("[dry-run] 3) tatsCnctrRatedList: 시군구별 향후 30일 집중률")
        log("[dry-run] API 호출 없음. 종료 코드 0.")
        return 0

    key = os.environ.get("DATA_GO_KR_KEY")
    if not key:
        warn("DATA_GO_KR_KEY 미등록 — API를 호출하지 않고 종료한다 "
             "(derive.py가 샘플 데이터로 폴백).")
        return 0

    now = datetime.now(KST)

    festivals = fetch_festivals(key, base)
    if festivals is None:
        warn("축제 수집 실패 — 직전 스냅샷을 유지한다.")
        return 0
    save("festivals.json", festivals)

    # 격자·시군구 집합은 축제 목록에서 파생한다.
    # 주의: KorService2 areacode/sigungucode는 관광공사 순번 코드라서
    # 법정동 5자리와 다르다. regions.json 역방향 보정표로 변환한다.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from derive import latlon_to_grid

    regions_path = ROOT / "data" / "regions.json"
    reverse_lawd: dict[tuple[int, int], str] = {}
    if regions_path.exists():
        table = json.loads(regions_path.read_text(encoding="utf-8"))
        for lawd, entry in table.get("sigungu", {}).items():
            reverse_lawd[(entry["tourAreaCode"], entry["tourSigunguCode"])] = lawd

    grids: set[tuple[int, int]] = set()
    lawds: set[str] = set()
    unmapped = 0
    for f in festivals:
        try:
            lat, lon = float(f["mapy"]), float(f["mapx"])
        except (KeyError, TypeError, ValueError):
            continue
        grids.add(latlon_to_grid(lat, lon))
        try:
            area = int(f["areacode"])
            sigungu = int(f["sigungucode"])
        except (KeyError, TypeError, ValueError):
            continue
        lawd = reverse_lawd.get((area, sigungu))
        if lawd:
            lawds.add(lawd)
        else:
            unmapped += 1
    if unmapped:
        warn(f"보정표에 없는 관광공사 지역코드 {unmapped}건 — "
             "해당 축제의 집중률은 시군구 평균으로 대체되지 않는다.")
    log(f"대상 격자 {len(grids)}개, 시군구 {len(lawds)}개")

    weather = fetch_weather(key, grids, now)
    if weather is not None:
        save("weather.json", weather)
    else:
        warn("예보 수집 실패 — 직전 weather.json을 유지한다.")

    congestion = fetch_congestion(key, lawds, base)
    if congestion is not None:
        save("congestion.json", congestion)
    else:
        warn("집중률 수집 실패 — 직전 congestion.json을 유지한다.")

    return 0


if __name__ == "__main__":
    sys.exit(main())
