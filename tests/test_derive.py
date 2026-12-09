"""pytest for scripts/derive.py — 격자 변환·점수식·폴백."""
import json
import os
import sys
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
os.chdir(ROOT)

import derive  # noqa: E402


def test_latlon_to_grid_reference_points():
    """기상청 활용가이드 격자·위경도 표 4점과 일치."""
    for (lat, lon), (ex, ey), name in derive.REFERENCE_POINTS:
        assert derive.latlon_to_grid(lat, lon) == (ex, ey), name


def test_latlon_to_grid_boundary_points():
    """제주·울릉도·독도: 격자 범위 안에 들고 서로 다른 칸이다.

    (가이드 표에 없는 지점이라 식으로만 계산 — 공식 표 대조는 아님.)
    """
    seen = set()
    for lat, lon, name in derive.BOUNDARY_POINTS:
        nx, ny = derive.latlon_to_grid(lat, lon)
        assert derive.grid_in_range(nx, ny), f"{name} out of range: {nx},{ny}"
        assert (nx, ny) not in seen, f"{name} collides"
        seen.add((nx, ny))
    # 울릉도·독도는 육지와 확실히 다른 칸
    assert derive.latlon_to_grid(37.50, 130.8667) != derive.latlon_to_grid(35.1770194, 129.0769528)


def test_latlon_to_grid_invalid():
    import pytest
    with pytest.raises(ValueError):
        derive.latlon_to_grid(126.98, 37.56)  # 위경도 바뀐 경우
    with pytest.raises(ValueError):
        derive.latlon_to_grid(91.0, 0.0)
    # (0,0)은 유효한 좌표지만 한국 격자 밖이다
    nx, ny = derive.latlon_to_grid(0.0, 0.0)
    assert not derive.grid_in_range(nx, ny)


def test_congestion_multiplier():
    assert derive.congestion_multiplier(None) is None
    assert derive.congestion_multiplier(0) == 0.0
    assert derive.congestion_multiplier(50) == 1.0
    assert derive.congestion_multiplier(75) == 1.5
    assert derive.congestion_multiplier(100) == 2.0


def test_compute_score():
    s, note = derive.compute_score(0, 1.0, 0)
    assert s == 100.0
    s, _ = derive.compute_score(100, 1.0, 0)
    assert s == 40.0
    s, _ = derive.compute_score(0, 1.5, 0)
    assert s == 80.0
    s, _ = derive.compute_score(0, 2.0, 0)
    assert s == 60.0
    s, _ = derive.compute_score(20, 1.1, 0)
    assert s == 84.0  # 100 - 12 - 4
    s, _ = derive.compute_score(0, 1.0, 100)
    assert s == 90.0  # 이동 100km -> -10
    # 미세먼지 항은 0, "미포함" 명시
    _, note = derive.compute_score(0, 1.0, 0)
    assert "미포함" in note
    # 값 없음 -> 중립값으로 계산하고 표기
    s, note = derive.compute_score(None, None, None)
    assert s == 100.0
    assert "없음" in note


def test_next_weekend():
    assert derive.next_weekend(date(2026, 12, 9)) == (date(2026, 12, 12), date(2026, 12, 13))  # 수요일
    assert derive.next_weekend(date(2026, 12, 12)) == (date(2026, 12, 12), date(2026, 12, 13))  # 토요일
    sat, sun = derive.next_weekend(date(2026, 12, 13))  # 일요일 -> 당일만
    assert sat == sun == date(2026, 12, 13)
    assert derive.next_weekend(date(2026, 12, 7)) == (date(2026, 12, 12), date(2026, 12, 13))  # 월요일


def test_correct_sigungu():
    with open(os.path.join(ROOT, "data", "regions.json"), encoding="utf-8") as fh:
        regions = json.load(fh)
    assert derive.correct_sigungu(regions, "1", "1") == "11110"
    assert derive.correct_sigungu(regions, "39", "1") == "50110"
    assert derive.correct_sigungu(regions, "32", "3") == "42150"
    assert derive.correct_sigungu(regions, "99", "99") is None


def _load_sample():
    fetched = {"mode": "sample", "festivals": [], "weather": {}, "concentration": {}}
    for name in ("festivals", "weather", "concentration"):
        with open(os.path.join(ROOT, "data", "sample", f"{name}.json"), encoding="utf-8") as fh:
            fetched[name] = json.load(fh)
    with open(os.path.join(ROOT, "data", "regions.json"), encoding="utf-8") as fh:
        regions = json.load(fh)
    return fetched, regions


def test_build_snapshot_sample():
    """샘플 데이터로 유효한 스냅샷이 나온다. 필터·조인·점수를 함께 검증."""
    fetched, regions = _load_sample()
    snap = derive.build_snapshot(fetched, regions, date(2026, 12, 9))
    assert snap["isSample"] is True
    assert snap["weekend"] == {"sat": "2026-12-12", "sun": "2026-12-13"}
    assert snap["total"] == 9
    assert snap["passed"] == 6
    assert snap["dropped"] == {"rain": 2, "crowd": 1, "other": 0}
    by_id = {f["id"]: f for f in snap["festivals"]}
    # 점수 순 정렬
    scores = [f["score"] for f in snap["festivals"]]
    assert scores == sorted(scores, reverse=True)
    # 서울빛초롱: POP 20, 배수 1.1 -> 84.0, near 조인
    f1 = by_id["SAMPLE-001"]
    assert f1["score"] == 84.0
    assert f1["region"] == "서울특별시 종로구"
    assert f1["congestion"]["matchLevel"] == "near"
    assert f1["congestion"]["multiplier"] == 1.1
    # 강릉: 시군구 평균 조인 (스팟이 3km 밖)
    f6 = by_id["SAMPLE-006"]
    assert f6["congestion"]["matchLevel"] == "sigungu"
    assert f6["score"] == 97.0
    # 실내 전시는 POP 85에도 탈락하지 않는다
    f9 = by_id["SAMPLE-009"]
    assert f9["indoor"] is True
    assert f9["weather"]["pop"] == 85
    assert f9["score"] == 42.6
    # 탈락한 축제는 목록에 없다
    assert "SAMPLE-002" not in by_id  # 강수 80
    assert "SAMPLE-003" not in by_id  # 혼잡 1.84
    assert "SAMPLE-008" not in by_id  # 강수 90
    # 모든 항목에 score·scoreNote·pm10Included가 있다
    for f in snap["festivals"]:
        assert "score" in f and "scoreNote" in f
        assert f["pm10Included"] is False
        assert f["congestion"]["note"] in ("한국관광공사 예측", "집중률 예측 없음")


def test_haversine():
    # 서울-부산 약 325km, 같은 지점은 0
    d = derive.haversine_km(37.5665, 126.9780, 35.1796, 129.0756)
    assert 300 < d < 350
    assert derive.haversine_km(37.5, 127.0, 37.5, 127.0) == 0.0
