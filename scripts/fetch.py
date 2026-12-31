#!/usr/bin/env python3
"""fetch.py — 축제레이더(Festival Radar) 수집 단계.

공공 API 3종을 빌드 타임에만 호출한다 (브라우저에서 직접 부르지 않는다 —
키 노출·CORS·일 1,000회 한도 문제 동시 해소).
키(DATA_GO_KR_KEY)는 환경변수에서만 읽는다. 키를 만들지 않는다.
키를 코드·이슈·PR·슬랙·로그 어디에도 남기지 않는다.
키가 없으면 샘플/폴백 데이터(data/sample/*.json)로 동작한다.

API 3종 (모두 공공누리 1유형 = 출처표시, 상업 이용 가능):
  1. 한국관광공사 국문 관광정보 GW (15101578, KorService2)
     - searchFestival2: 축제 목록 (eventStartDate 함정 주의 — 시작일 기준이라
       오늘을 넣으면 진행 중 축제가 빠진다. 과거 날짜를 넣고 클라이언트에서 거른다)
     - detailIntro2 (contentTypeId=15): eventplace / usetimefestival
     - detailCommon2: homepage / tel
  2. 기상청 단기예보 (15084084, getVilageFcst)
     - 발표 02·05·08·11·14·17·20·23 KST (+10분), 격자 nx·ny
  3. 한국관광공사 관광지 집중률 30일 예측 (15128555, tatsCnctrRatedList)
     - areaCd·signguCd(법정동 5자리), baseYmd, cnctrRate(0~100)

집중률 엔드포인트 (2026-12-09 확정):
  공공데이터포털 15128555 상세 페이지의 "호출 주소"가
  .../B551011/TatsCnctrRateService/tatsCnctrRatedList 다. 이전 값
  (TatsCnctrRatedService)은 서비스 경로 오타로, 모든 호출이
  HTTP 400 / returnReasonCode 12(해당 오픈API 서비스가 없거나 폐기됨)로 떨어졌다
  (2026-12-09 22:16 라이브 스냅샷: concentration 0/35 sigungu).
  파라미터도 문서 기준: areaCd=법정동 시도 2자리, signguCd=법정동 5자리 전체
  (예: areaCd 51 / signguCd 51130). baseYmd는 요청변수에 없다(응답 필드).
  호출이 실패하면 경고만 남기고 집중률 없이 계속한다 (빌드를 깨지 않는다).

출력:
  - data/raw/<YYYYMMDDHH>/ 원본 응답 (레포 커밋 금지 — .gitignore)
  - data/fetched.json (derive.py 입력, 정규화 중간 데이터)
표준 라이브러리만 쓴다.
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

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from derive import next_weekend, resolve_code5  # noqa: E402

KST = timezone(timedelta(hours=9))

KTO_BASE = "https://apis.data.go.kr/B551011/KorService2"
KMA_BASE = "https://apis.data.go.kr/1360000/VilageFcstInfoService_2.0"
# 미검증: 서비스 경로를 포털 페이지에서 확인하지 못했다. 실 키 첫 호출 시
# data.go.kr "개방 데이터 활용 매뉴얼(관광지 집중률 ...)v4.1.zip"과 대조해 확정할 것.
CONCENTRATION_ENDPOINT = (
    "https://apis.data.go.kr/B551011/TatsCnctrRateService/tatsCnctrRatedList"
)

USER_AGENT = "FestivalRadar/1.0 (+https://jjoljjol.github.io/festival-radar/)"
DETAIL_CAP = 60  # 상세정보(detailIntro2/detailCommon2) 호출 상한 (일 1,000회 한도 보호)


def _is_num(v) -> bool:
    try:
        float(v)
        return True
    except (TypeError, ValueError):
        return False


RETRIES = 2  # 일시적 네트워크 오류(SSL handshake timeout 등) 재시도 횟수


def _get_json(url: str, timeout: int = 30) -> dict:
    """JSON GET. 네트워크 오류는 RETRIES회까지 재시도한다.

    HTTP 4xx/5xx(HTTPError)는 재시도해도 결과가 같으므로 즉시 올린다.
    (2026-12-09 22:26 스냅샷: SSL handshake timeout 2건으로 부산 중구·울산 남구
     집중률이 비었다. 하루 1회 도는 크론이라 일시 오류에 다시 걸리면 그날은 끝이다.)
    """
    last: Exception | None = None
    for attempt in range(RETRIES + 1):
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.load(resp)
        except urllib.error.HTTPError:
            raise
        except Exception as exc:  # noqa: BLE001 — URLError·timeout·JSON 깨짐
            last = exc
            if attempt < RETRIES:
                time.sleep(1.5 * (attempt + 1))
    raise last  # type: ignore[misc]


def _short_error(exc: Exception) -> str:
    """실패 사유를 키 노출 없이 짧게. data.go.kr 400/403 본문의 사유 코드를 살린다.

    HTTPError 본문은 {"OpenAPI_ServiceResponse": {"cmmMsgHeader": {...}}} 형태로
    returnReasonCode/returnAuthMsg를 담는다. 본문에 URL(서비스키)은 들어 있지 않다.
    """
    if isinstance(exc, urllib.error.HTTPError):
        try:
            body = exc.read().decode("utf-8", "replace")
            msg = json.loads(body)["OpenAPI_ServiceResponse"]["cmmMsgHeader"]
            return (f"HTTP {exc.code} reasonCode={msg.get('returnReasonCode')} "
                    f"{msg.get('errMsg')} ({msg.get('returnAuthMsg')})")
        except Exception:  # noqa: BLE001
            return f"HTTP {exc.code}"
    return f"{type(exc).__name__}: {exc}"


def _safe_error(exc: Exception) -> str:
    """로그용 오류 요약 — 예외 문자열에 섞일 수 있는 URL(서비스키)을 버린다."""
    if isinstance(exc, urllib.error.HTTPError):
        return _short_error(exc)
    return type(exc).__name__


# searchFestival2 페이지 호출 중 발생한 예외 요약 (원인 구분용, URL/키 없음)
festival_api_errors: list[str] = []


# 정상 응답 코드. data.go.kr 표준 봉투는 "0000"을 쓰지만, 기상청
# VilageFcstInfoService_2.0은 "00"(NORMAL_SERVICE)을 쓴다. 둘 다 성공으로 본다.
# ("00"을 거부하면 예보가 정상 수신되고도 전부 버려진다 — 2026-12-09 라이브 0/38 셀.)
OK_RESULT_CODES = ("0000", "00")


def _unwrap(data: dict, operation: str) -> list:
    """data.go.kr 표준 응답 봉투(response.header.resultCode / body.items.item)."""
    header = data.get("response", {}).get("header", {})
    if header.get("resultCode") not in OK_RESULT_CODES:
        raise RuntimeError(f"{operation} {header.get('resultCode')}: {header.get('resultMsg')}")
    body = data.get("response", {}).get("body") or {}
    items = body.get("items") if isinstance(body, dict) else None
    # 결과 0건이면 items 자체가 ""(빈 문자열)로 오거나(item이 아예 없음) 빈 목록이다.
    # ""에 .get()을 부르면 'str' object has no attribute 'get'로 죽는다
    # (2026-12-09 라이브 5건: 인천 제물포구·영종구, 전남광주 3곳 = 데이터 없음).
    if isinstance(items, dict):
        items = items.get("item", [])
    if isinstance(items, dict):
        items = [items]
    if not isinstance(items, list):
        return []
    return [it for it in items if isinstance(it, dict)]


def _kto_url(operation: str, key: str, extra: dict) -> str:
    q = {"serviceKey": key, "MobileOS": "ETC", "MobileApp": "FestivalRadar",
         "_type": "json", **extra}
    return f"{KTO_BASE}/{operation}?{urllib.parse.urlencode(q)}"


def _kma_url(key: str, extra: dict) -> str:
    q = {"serviceKey": key, "dataType": "JSON", **extra}
    return f"{KMA_BASE}/getVilageFcst?{urllib.parse.urlencode(q)}"


def latest_kma_base(now: datetime) -> tuple[str, str]:
    """가장 최근에 발표된 단기예보 슬롯 (02·05·08·11·14·17·20·23, +10분)."""
    slots = [2, 5, 8, 11, 14, 17, 20, 23]
    cur = now - timedelta(minutes=10)
    for h in reversed(slots):
        if cur.hour >= h:
            return cur.strftime("%Y%m%d"), f"{h:02d}00"
    prev = cur - timedelta(days=1)
    return prev.strftime("%Y%m%d"), "2300"


# ---------------------------------------------------------------------------
# 수집기
# ---------------------------------------------------------------------------
def fetch_festivals(key: str, base: date) -> list[dict]:
    """향후 3개월 축제 목록 (searchFestival2, 페이지네이션)."""
    start_q = (base - timedelta(days=90)).strftime("%Y%m%d")
    end_q = (base + timedelta(days=90)).strftime("%Y%m%d")
    out: list[dict] = []
    festival_api_errors.clear()
    page = 1
    while True:
        # 한 페이지 호출이 예외로 죽어도 전체 수집을 멈추지 않는다.
        # 이미 받은 페이지만 반환하고 경고를 남긴다 (validate/한도/네트워크 오류).
        try:
            data = _get_json(_kto_url("searchFestival2", key, {
                "eventStartDate": start_q, "eventEndDate": end_q,
                "numOfRows": 1000, "pageNo": page, "arrange": "A",
            }))
            items = _unwrap(data, "searchFestival2")
        except Exception as exc:  # noqa: BLE001 - 수집 실패는 치명적이지 않다
            festival_api_errors.append(f"page {page} {type(exc).__name__}")
            print(f"[fetch] WARN: searchFestival2 page {page}: {_safe_error(exc)}",
                  file=sys.stderr)
            break
        if not items:
            break
        out.extend(items)
        try:
            total = int(data.get("response", {}).get("body", {}).get("totalCount", len(items)))
        except (TypeError, ValueError):
            total = len(out)
        if len(out) >= total or len(items) < 1000:
            break
        page += 1
        if page > 10:
            print("[fetch] WARN: festival pages capped at 10", file=sys.stderr)
            break
    # 클라이언트 필터: [오늘, 오늘+90일]과 겹치는 것만
    lo, hi = base, base + timedelta(days=90)
    kept = []
    for f in out:
        try:
            s = datetime.strptime(str(f["eventstartdate"]), "%Y%m%d").date()
            e = datetime.strptime(str(f["eventenddate"]), "%Y%m%d").date()
        except (KeyError, ValueError):
            continue
        if e >= lo and s <= hi:
            kept.append(f)
    print(f"[fetch] festivals: raw {len(out)} -> window {len(kept)}", file=sys.stderr)
    return kept


def fetch_details(key: str, festivals: list[dict], sat: date, sun: date) -> None:
    """주말과 겹치는 축제만 상세정보로 보강 (일 1,000회 한도 보호, 상한 60건)."""
    targets = []
    for f in festivals:
        try:
            s = datetime.strptime(str(f["eventstartdate"]), "%Y%m%d").date()
            e = datetime.strptime(str(f["eventenddate"]), "%Y%m%d").date()
        except (KeyError, ValueError):
            continue
        if e >= sat and s <= sun:
            targets.append(f)
    if len(targets) > DETAIL_CAP:
        print(f"[fetch] WARN: detail targets {len(targets)} > cap {DETAIL_CAP}; "
              f"first {DETAIL_CAP} only", file=sys.stderr)
        targets = targets[:DETAIL_CAP]
    for f in targets:
        cid = f.get("contentid")
        if not cid:
            continue
        try:
            items = _unwrap(_get_json(_kto_url("detailIntro2", key, {
                "contentId": cid, "contentTypeId": 15, "numOfRows": 10, "pageNo": 1,
            })), "detailIntro2")
            if items:
                f["eventplace"] = items[0].get("eventplace", "")
                f["usetimefestival"] = items[0].get("usetimefestival", "")
        except Exception as exc:  # noqa: BLE001 - 상세정보 실패는 치명적이지 않다
            print(f"[fetch] WARN: detailIntro2 {cid}: {exc}", file=sys.stderr)
        try:
            items = _unwrap(_get_json(_kto_url("detailCommon2", key, {
                "contentId": cid, "numOfRows": 10, "pageNo": 1,
            })), "detailCommon2")
            if items:
                f["homepage"] = items[0].get("homepage", "")
                f["tel"] = items[0].get("tel", "")
        except Exception as exc:  # noqa: BLE001
            print(f"[fetch] WARN: detailCommon2 {cid}: {exc}", file=sys.stderr)


def fetch_weather(key: str, cells: set[tuple[int, int]], now: datetime) -> dict:
    """격자 셀별 단기예보 (셀당 1회). 일자별 대표값: POP 최대, TMP 최대, WSD 최대."""
    from derive import latlon_to_grid  # noqa: F401  (cells는 이미 격자)
    base_date, base_time = latest_kma_base(now)
    out: dict[str, dict] = {}
    for nx, ny in sorted(cells):
        try:
            data = _get_json(_kma_url(key, {
                "numOfRows": 1000, "pageNo": 1,
                "base_date": base_date, "base_time": base_time,
                "nx": nx, "ny": ny,
            }))
            items = _unwrap(data, "getVilageFcst")
        except Exception as exc:  # noqa: BLE001
            print(f"[fetch] WARN: weather {nx},{ny}: {exc}", file=sys.stderr)
            continue
        # 일자·시간별 원본을 모은 뒤 일자 대표값으로 축소한다.
        # POP = 일자 최대 강수확률, PCP = 그 시간대의 강수량, TMP/WSD = 일자 최대.
        hours: dict[str, dict[str, dict]] = {}
        for it in items:
            fcst_date = str(it.get("fcstDate", ""))
            fcst_time = str(it.get("fcstTime", ""))
            cat = it.get("category")
            val = it.get("fcstValue")
            if not fcst_date or cat not in ("POP", "PCP", "TMP", "WSD"):
                continue
            hours.setdefault(fcst_date, {}).setdefault(fcst_time, {})[cat] = val
        days: dict[str, dict] = {}
        for fcst_date, by_time in hours.items():
            pops = []
            for t, cats in by_time.items():
                try:
                    pops.append((float(cats["POP"]), t))
                except (KeyError, TypeError, ValueError):
                    pass
            if not pops:
                continue
            max_pop, max_time = max(pops)
            hour = by_time[max_time]
            tmps = [float(c["TMP"]) for c in by_time.values()
                    if c.get("TMP") is not None and _is_num(c["TMP"])]
            wsds = [float(c["WSD"]) for c in by_time.values()
                    if c.get("WSD") is not None and _is_num(c["WSD"])]
            days[fcst_date] = {
                "pop": max_pop,
                "pcp": hour.get("PCP"),
                "tmp": max(tmps) if tmps else None,
                "wsd": max(wsds) if wsds else None,
            }
        out[f"{nx},{ny}"] = {"baseDate": base_date, "baseTime": base_time, "days": days}
    print(f"[fetch] weather: {len(out)}/{len(cells)} cells", file=sys.stderr)
    return out


def collect_codes5(regions: dict, festivals: list[dict]) -> set[str]:
    """축제 목록 -> 법정동 5자리 집합 (집중률 조회 키).

    areacode/sigungucode가 비어 있는 응답(2026-01-12 이후 KorService2)은
    resolve_code5가 lDongRegnCd/lDongSignguCd로 폴백한다.
    """
    codes5: set[str] = set()
    for f in festivals:
        code5 = resolve_code5(regions, f)
        if code5:
            codes5.add(code5)
    return codes5


def fetch_concentration(key: str, codes5: set[str], base: date) -> dict:
    """시군구(법정동 5자리)별 관광지 집중률 30일 예측.

    응답 스키마가 미검증이라 필드명을 여러 후보로 받아들인다.
    호출 실패 시 경고만 남기고 빈 dict를 돌려준다 (빌드를 깨지 않는다).
    """
    out: dict[str, dict] = {}
    for code5 in sorted(codes5):
        if len(code5) != 5:
            continue
        # signguCd는 법정동 5자리 전체를 요구한다(문서 요청변수 표 샘플 51130).
        q = {"serviceKey": key, "MobileOS": "ETC", "MobileApp": "FestivalRadar",
             "_type": "json", "numOfRows": 1000, "pageNo": 1,
             "areaCd": code5[:2], "signguCd": code5}
        url = f"{CONCENTRATION_ENDPOINT}?{urllib.parse.urlencode(q)}"
        try:
            data = _get_json(url)
            items = _unwrap(data, "tatsCnctrRatedList")
        except Exception as exc:  # noqa: BLE001
            # 응답 본문의 사유 코드는 남기고 URL(서비스키 포함)은 절대 남기지 않는다.
            print(f"[fetch] WARN: concentration {code5}: {_short_error(exc)}", file=sys.stderr)
            continue
        spots: dict[str, dict] = {}
        avg: dict[str, list[float]] = {}
        for it in items:
            rate = None
            for k in ("cnctrRate", "cnctrRt", "rate"):
                if it.get(k) is not None:
                    try:
                        rate = float(it[k])
                        break
                    except (TypeError, ValueError):
                        pass
            if rate is None:
                continue
            ymd = str(it.get("baseYmd") or it.get("predYmd") or it.get("ymd") or "")
            name = str(it.get("tAtsNm") or it.get("spotNm") or it.get("tatsNm")
                       or it.get("name") or "")
            lat = it.get("mapY") or it.get("lat")
            lon = it.get("mapX") or it.get("lon")
            if name and lat is not None and lon is not None:
                try:
                    spot = spots.setdefault(name, {"name": name, "lat": float(lat),
                                                   "lon": float(lon), "rates": {}})
                    if ymd:
                        spot["rates"][ymd] = rate
                except (TypeError, ValueError):
                    pass
            if ymd:
                avg.setdefault(ymd, []).append(rate)
        out[code5] = {
            "spots": list(spots.values()),
            "avg": {d: round(sum(v) / len(v), 1) for d, v in avg.items()},
        }
    print(f"[fetch] concentration: {len(out)}/{len(codes5)} sigungu", file=sys.stderr)
    return out


# ---------------------------------------------------------------------------
# 샘플 모드
# ---------------------------------------------------------------------------
def load_sample(root: str) -> dict:
    fetched: dict = {"mode": "sample", "festivals": [], "weather": {}, "concentration": {}}
    for name in ("festivals", "weather", "concentration"):
        path = os.path.join(root, "data", "sample", f"{name}.json")
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                fetched[name] = json.load(fh)
        else:
            print(f"[fetch] WARN: sample file missing: {path}", file=sys.stderr)
    return fetched


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser(description="축제레이더 수집 (공공 API 3종)")
    ap.add_argument("--dry-run", action="store_true",
                    help="네트워크 없이 수집 계획만 출력")
    ap.add_argument("--out", default="data/fetched.json",
                    help="정규화 중간 데이터 (기본 data/fetched.json)")
    ap.add_argument("--raw-dir", default=None,
                    help="원본 캐시 디렉토리 (기본 data/raw/<YYYYMMDDHH>)")
    ap.add_argument("--base-date", default=None,
                    help="기준일 YYYY-MM-DD (기본: 오늘 KST)")
    args = ap.parse_args()

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    os.chdir(root)
    now = datetime.now(KST)
    base = datetime.strptime(args.base_date, "%Y-%m-%d").date() if args.base_date else now.date()
    sat, sun = next_weekend(base)

    key = os.environ.get("DATA_GO_KR_KEY", "").strip()
    if args.dry_run:
        print(f"[fetch] dry-run: base {base} weekend {sat}~{sun}")
        print(f"[fetch] key: {'present' if key else 'ABSENT -> sample mode'}")
        print("[fetch] endpoints:")
        print(f"  festival: {KTO_BASE}/searchFestival2 (+ detailIntro2/detailCommon2)")
        print(f"  weather:  {KMA_BASE}/getVilageFcst")
        print(f"  concentration: {CONCENTRATION_ENDPOINT}")
        return 0

    if not key:
        print("[fetch] DATA_GO_KR_KEY 없음 — 샘플/폴백 모드로 동작합니다.",
              file=sys.stderr)
        fetched = load_sample(root)
        fetched["generatedAt"] = now.isoformat(timespec="seconds")
        os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(fetched, fh, ensure_ascii=False, indent=2)
        print(f"[fetch] sample mode: {len(fetched['festivals'])} festivals -> {args.out}")
        return 0

    # --- live mode ---
    from derive import latlon_to_grid, load_regions
    regions = load_regions("data/regions.json")
    raw_dir = args.raw_dir or now.strftime("data/raw/%Y%m%d%H")
    os.makedirs(raw_dir, exist_ok=True)

    festival_api_errors.clear()
    festivals = fetch_festivals(key, base)
    if not festivals:
        # 0건 스냅샷이 정상 스냅샷을 덮지 않게 라이브 모드에서만 실패한다.
        # (샘플 모드는 기존대로 0건이어도 통과)
        if festival_api_errors:
            print("[fetch] ERROR: live festival collection returned 0 — "
                  f"cause=API_EXCEPTION ({'; '.join(festival_api_errors)})",
                  file=sys.stderr)
        else:
            print("[fetch] ERROR: live festival collection returned 0 — "
                  "cause=NO_ITEMS (API 예외 없음, 수집 0건)", file=sys.stderr)
        return 1
    fetch_details(key, festivals, sat, sun)

    cells: set[tuple[int, int]] = set()
    for f in festivals:
        try:
            cells.add(latlon_to_grid(float(f["mapy"]), float(f["mapx"])))
        except (KeyError, TypeError, ValueError):
            pass
    codes5 = collect_codes5(regions, festivals)

    weather = fetch_weather(key, cells, now)
    concentration = fetch_concentration(key, codes5, base)

    fetched = {
        "mode": "live",
        "generatedAt": now.isoformat(timespec="seconds"),
        "baseDate": base.isoformat(),
        "festivals": festivals,
        "weather": weather,
        "concentration": concentration,
    }
    with open(os.path.join(raw_dir, "fetched.json"), "w", encoding="utf-8") as fh:
        json.dump(fetched, fh, ensure_ascii=False, indent=2)
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(fetched, fh, ensure_ascii=False, indent=2)
    print(f"[fetch] live mode: {len(festivals)} festivals, {len(weather)} cells, "
          f"{len(concentration)} sigungu -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
