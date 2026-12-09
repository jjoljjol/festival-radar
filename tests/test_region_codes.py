"""pytest for 지역코드 폴백 — areacode 없이 lDong*만 오는 searchFestival2 응답.

공공데이터포털 변경 안내(2026-01-12)로 응답에서 areacode/sigungucode가 빠지고
lDongRegnCd/lDongSignguCd로 대체됐다. 폴백이 사라지면 시군구 집중률 조인이
0건이 되므로, 그 회귀를 여기서 잡는다.
"""
import json
import os
import sys
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
os.chdir(ROOT)

import derive  # noqa: E402
import fetch  # noqa: E402


def _regions():
    with open(os.path.join(ROOT, "data", "regions.json"), encoding="utf-8") as fh:
        return json.load(fh)


def _lodong(cid, regn, signgu, lat="37.5636", lon="126.9800"):
    """KorService2 실제 응답 형태: areacode/sigungucode 없이 lDong*만."""
    return {"contentid": str(cid), "title": f"축제{cid}",
            "eventstartdate": "20261212", "eventenddate": "20261213",
            "mapx": lon, "mapy": lat,
            "lDongRegnCd": regn, "lDongSignguCd": signgu}


def test_lodong_code5_formats():
    assert derive.lodong_code5("11", "110") == "11110"
    assert derive.lodong_code5("11", "11110") == "11110"
    assert derive.lodong_code5(11, 110) == "11110"
    assert derive.lodong_code5("11", "140") == "11140"
    # 형식이 맞지 않으면 None (엉뚱한 5자리를 만들지 않는다)
    assert derive.lodong_code5("11", "40") is None
    assert derive.lodong_code5("11", "99999") is None
    assert derive.lodong_code5("", "110") is None
    assert derive.lodong_code5(None, None) is None


def test_resolve_code5_prefers_areacode_then_lodong():
    regions = _regions()
    # ① 기존 경로 (areacode + 보정표)
    assert derive.resolve_code5(regions, {"areacode": "1", "sigungucode": "1"}) == "11110"
    # ② areacode는 있지만 보정표에 없음 -> lDong 폴백
    assert derive.resolve_code5(regions, {"areacode": "99", "sigungucode": "99",
                                          "lDongRegnCd": "26", "lDongSignguCd": "110"}) == "26110"
    # ③ areacode 키 자체가 없음 -> lDong 폴백
    assert derive.resolve_code5(regions, {"lDongRegnCd": "11", "lDongSignguCd": "110"}) == "11110"
    # ④ 둘 다 없음
    assert derive.resolve_code5(regions, {}) is None


def test_build_snapshot_joins_sigungu_by_lodong():
    """회귀 방지: areacode 없는 응답(lDong*만)도 시군구 집중률 조인이 붙는다."""
    fetched = {
        "mode": "live",
        "festivals": [_lodong("LODONG-1", "11", "110")],  # 서울 종로구
        "weather": {"60,127": {"days": {"20261212": {"pop": 10}}}},
        "concentration": {"11110": {"spots": [], "avg": {"20261212": 60.0}}},
    }
    snap = derive.build_snapshot(fetched, _regions(), date(2026, 12, 9))

    assert snap["passed"] == 1
    f = snap["festivals"][0]
    assert f["congestion"]["matchLevel"] == "sigungu"
    assert f["congestion"]["rate"] == 60.0
    assert f["congestion"]["multiplier"] == 1.2
    assert f["score"] == 86.0  # 100 - 0.6*10 - 40*0.2


def test_collect_codes5_areacode_path_unchanged():
    """areacode/sigungucode가 있는 응답은 기존 보정표 경로 그대로."""
    codes5 = fetch.collect_codes5(_regions(), [
        {"areacode": "1", "sigungucode": "1"},
        {"areacode": "6", "sigungucode": "1"},
    ])
    assert codes5 == {"11110", "26110"}


def test_collect_codes5_falls_back_to_lodong():
    """areacode가 비어 있고 lDong*만 있어도 5자리를 만든다."""
    codes5 = fetch.collect_codes5(_regions(), [
        _lodong(1, "11", "110"),     # 3자리 시군구
        _lodong(2, "26", "110"),
        _lodong(3, "11", "11110"),   # 5자리 시군구
        _lodong(4, "", "110"),       # 시도 없음 -> 무시
    ])
    assert codes5 == {"11110", "26110"}


def test_fetch_festivals_lodong_reaches_concentration_codes(monkeypatch):
    """회귀 방지: 실제 응답 형태(lDong*)로 수집해도 sigungu 집합이 0이 아니다."""
    def fake_get_json(url, timeout=30):
        return {"response": {"header": {"resultCode": "0000"},
                             "body": {"items": {"item": [
                                 _lodong(1, "11", "110"),
                                 _lodong(2, "26", "110"),
                             ]}, "totalCount": 2}}}

    monkeypatch.setattr(fetch, "_get_json", fake_get_json)
    festivals = fetch.fetch_festivals("dummy-key", date(2026, 12, 9))
    codes5 = fetch.collect_codes5(_regions(), festivals)
    assert len(festivals) == 2
    assert codes5 == {"11110", "26110"}
