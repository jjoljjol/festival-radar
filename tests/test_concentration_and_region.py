"""pytest for 집중률 조회(엔드포인트·파라미터)와 지역 표시명.

2026-12-09 라이브 스냅샷에서 잡은 두 구멍을 고정한다.
  ① 집중률: 서비스 경로 오타(TatsCnctrRatedService)로 전 호출 HTTP 400,
     signguCd도 5자리 전체가 아닌 3자리를 보내고 있었다 → concentration 0/35.
  ② region: areacode/sigungucode가 응답에서 빠져 표시명이 빈 문자열이었다 → 0/34.
"""
import io
import json
import os
import sys
import urllib.error
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
os.chdir(ROOT)

import derive  # noqa: E402
import fetch  # noqa: E402


def _regions():
    with open(os.path.join(ROOT, "data", "regions.json"), encoding="utf-8") as fh:
        return json.load(fh)


def _envelope(items):
    return {"response": {"header": {"resultCode": "0000", "resultMsg": "OK"},
                         "body": {"items": {"item": items}, "totalCount": len(items)}}}


# --- ① 집중률 ---------------------------------------------------------------

def test_concentration_endpoint_path_is_the_registered_service():
    """문서상 호출 주소는 TatsCnctrRateService (Rated 아님)."""
    assert fetch.CONCENTRATION_ENDPOINT.endswith(
        "/B551011/TatsCnctrRateService/tatsCnctrRatedList")


def test_concentration_query_uses_full_lodong_signgu_and_no_baseymd(monkeypatch):
    seen = []

    def fake_get_json(url, timeout=30):
        seen.append(url)
        return _envelope([])

    monkeypatch.setattr(fetch, "_get_json", fake_get_json)
    fetch.fetch_concentration("dummy-key", {"51130"}, date(2026, 12, 9))

    assert len(seen) == 1
    q = dict(p.split("=", 1) for p in seen[0].split("?", 1)[1].split("&"))
    assert q["areaCd"] == "51"
    assert q["signguCd"] == "51130"      # 5자리 전체 (3자리 '130' 아님)
    assert "baseYmd" not in q            # 요청변수에 없는 항목은 보내지 않는다
    assert q["serviceKey"] == "dummy-key"


def test_concentration_parses_tatsnm_and_builds_sigungu_average(monkeypatch):
    rows = [
        {"baseYmd": "20261212", "areaCd": "51", "signguCd": "51130",
         "tAtsNm": "간현관광지", "cnctrRate": "20.0"},
        {"baseYmd": "20261212", "areaCd": "51", "signguCd": "51130",
         "tAtsNm": "소금산출렁다리", "cnctrRate": "40.0"},
        {"baseYmd": "20261213", "areaCd": "51", "signguCd": "51130",
         "tAtsNm": "간현관광지", "cnctrRate": "10.0"},
    ]
    monkeypatch.setattr(fetch, "_get_json", lambda url, timeout=30: _envelope(rows))
    out = fetch.fetch_concentration("dummy-key", {"51130"}, date(2026, 12, 9))

    assert out["51130"]["avg"] == {"20261212": 30.0, "20261213": 10.0}
    # 좌표가 응답에 없으므로 스팟(3km) 조인은 비고, 시군구 평균으로 떨어진다.
    assert out["51130"]["spots"] == []


def test_lodong_festival_gets_sigungu_congestion_end_to_end(monkeypatch):
    """lDong*만 있는 응답 -> 집중률 질의 -> build_snapshot 혼잡도 조인까지."""
    captured = {}

    def fake_get_json(url, timeout=30):
        captured["url"] = url
        return _envelope([
            {"baseYmd": "20261212", "tAtsNm": "간현관광지", "cnctrRate": "60.0"},
        ])

    monkeypatch.setattr(fetch, "_get_json", fake_get_json)
    festival = {"contentid": "X1", "title": "강릉 로컬 푸드 팝업",
                "eventstartdate": "20261212", "eventenddate": "20261213",
                "addr1": "강원특별자치도 강릉시 성남동 109-1",
                "mapy": "37.7517", "mapx": "128.8966",
                "lDongRegnCd": "51", "lDongSignguCd": "150"}
    codes5 = fetch.collect_codes5(_regions(), [festival])
    assert codes5 == {"51150"}
    conc = fetch.fetch_concentration("dummy-key", codes5, date(2026, 12, 9))
    assert "signguCd=51150" in captured["url"]

    snap = derive.build_snapshot(
        {"mode": "live", "festivals": [festival],
         "weather": {"93,132": {"days": {"20261212": {"pop": 30}}}},
         "concentration": conc}, _regions(), date(2026, 12, 9))
    f = snap["festivals"][0]
    assert f["region"] == "강원특별자치도 강릉시"
    assert f["congestion"]["matchLevel"] == "sigungu"
    assert f["congestion"]["rate"] == 60.0
    assert f["congestion"]["multiplier"] == 1.2


def test_short_error_keeps_reason_code_and_never_leaks_the_url():
    body = json.dumps({"OpenAPI_ServiceResponse": {"cmmMsgHeader": {
        "errMsg": "NO_OPENAPI_SERVICE_ERROR",
        "returnAuthMsg": "해당 오픈API 서비스가 없거나 폐기됨",
        "returnReasonCode": "12"}}}).encode()
    exc = urllib.error.HTTPError("https://apis.data.go.kr/x?serviceKey=SECRET",
                                 400, "Bad Request", {}, io.BytesIO(body))
    msg = fetch._short_error(exc)
    assert "reasonCode=12" in msg and "NO_OPENAPI_SERVICE_ERROR" in msg
    assert "SECRET" not in msg


# --- ② 지역 표시명 ---------------------------------------------------------

def test_region_name_from_addr():
    assert derive.region_name_from_addr("강원특별자치도 강릉시 성남동 109-1") == "강원특별자치도 강릉시"
    assert derive.region_name_from_addr("서울특별시 종로구 삼청로 30") == "서울특별시 종로구"
    assert derive.region_name_from_addr("부산광역시 해운대구 우동") == "부산광역시 해운대구"
    assert derive.region_name_from_addr("경기도 수원시 장안구 조원동") == "경기도 수원시"
    assert derive.region_name_from_addr("세종특별자치시 조치원읍") == "세종특별자치시"
    assert derive.region_name_from_addr("제주특별자치도 서귀포시 중문동") == "제주특별자치도 서귀포시"
    assert derive.region_name_from_addr("") == ""
    assert derive.region_name_from_addr("강원특별자치도") == "강원특별자치도"


def test_resolve_region_name_prefers_table_then_addr():
    regions = _regions()
    # 보정표에 있는 조합은 표 이름 그대로
    assert derive.resolve_region_name(
        regions, {"areacode": "1", "sigungucode": "1", "addr1": "다른 주소"}) == "서울특별시 종로구"
    # areacode가 없으면 addr1
    assert derive.resolve_region_name(
        regions, {"addr1": "전북특별자치도 전주시 완산구 효자동"}) == "전북특별자치도 전주시"
    # 둘 다 없으면 빈 값
    assert derive.resolve_region_name(regions, {}) == ""


# --- ③ 응답 0건·일시 오류 ---------------------------------------------------

def test_unwrap_zero_rows_does_not_crash():
    """결과 0건이면 item이 ""로 온다 — 문자 순회로 죽지 않고 빈 목록."""
    data = {"response": {"header": {"resultCode": "0000"},
                         "body": {"items": {"item": ""}, "totalCount": 0}}}
    assert fetch._unwrap(data, "tatsCnctrRatedList") == []


def test_concentration_zero_rows_records_empty_sigungu(monkeypatch):
    monkeypatch.setattr(fetch, "_get_json", lambda url, timeout=30: {
        "response": {"header": {"resultCode": "0000"},
                     "body": {"items": {"item": ""}, "totalCount": 0}}})
    out = fetch.fetch_concentration("dummy-key", {"28125"}, date(2026, 12, 9))
    assert out == {"28125": {"spots": [], "avg": {}}}


def test_get_json_retries_transient_network_error(monkeypatch):
    calls = {"n": 0}

    class FakeResp(io.StringIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def flaky(req, timeout=30):
        calls["n"] += 1
        if calls["n"] == 1:
            raise urllib.error.URLError("_ssl.c:994: The handshake operation timed out")
        return FakeResp(json.dumps({"ok": True}))

    monkeypatch.setattr(fetch.urllib.request, "urlopen", flaky)
    monkeypatch.setattr(fetch.time, "sleep", lambda s: None)
    assert fetch._get_json("https://example.invalid/x") == {"ok": True}
    assert calls["n"] == 2


def test_get_json_does_not_retry_http_error(monkeypatch):
    calls = {"n": 0}

    def boom(req, timeout=30):
        calls["n"] += 1
        raise urllib.error.HTTPError("u", 400, "Bad Request", {}, io.BytesIO(b"{}"))

    monkeypatch.setattr(fetch.urllib.request, "urlopen", boom)
    monkeypatch.setattr(fetch.time, "sleep", lambda s: None)
    try:
        fetch._get_json("https://example.invalid/x")
        raise AssertionError("HTTPError가 올라와야 한다")
    except urllib.error.HTTPError:
        pass
    assert calls["n"] == 1


def test_unwrap_items_field_is_empty_string():
    """결과 0건 응답은 items 자체가 ""로 온다 (request.txt 실측 형태)."""
    data = {"response": {"header": {"resultCode": "0000"},
                         "body": {"items": "", "totalCount": 0}}}
    assert fetch._unwrap(data, "tatsCnctrRatedList") == []


def test_unwrap_single_item_object():
    """1건이면 item이 dict 하나로 온다."""
    data = {"response": {"header": {"resultCode": "0000"},
                         "body": {"items": {"item": {"cnctrRate": "20"}}}}}
    assert fetch._unwrap(data, "tatsCnctrRatedList") == [{"cnctrRate": "20"}]
