"""폴백·조인·파생 파이프라인 단위 테스트.

- 원본(data/raw)이 없으면 샘플로 파생하고 source="sample"이다.
- 집중률 조인: 3km 이내 exact, 없으면 시군구 평균 sigungu, 없으면 none.
- --sample 강제 사용 시에도 동일하게 동작한다.
"""

import json
import subprocess
import sys
from datetime import date
from pathlib import Path

from derive import derive, load_regions, match_congestion

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"


def load_sample(name):
    return json.loads((ROOT / "data" / "sample" / name).read_text(encoding="utf-8"))


def test_derive_sample_produces_six_festivals():
    regions = load_regions()
    result = derive(load_sample("festivals.json"), load_sample("weather.json"),
                    load_sample("congestion.json"), regions,
                    date(2026, 12, 9), (37.5665, 126.9780))
    assert result["summary"]["total"] == 6
    assert result["summary"]["weekendCount"] == 3  # 12/12~13 개최 3곳
    assert result["summary"]["droppedByRain"] == 1  # 춘천 POP 80
    assert result["summary"]["droppedByCongestion"] == 3  # 춘천 2.6배·전시 1.6배·해돋이 1.9배
    by_id = {f["contentid"]: f for f in result["festivals"]}
    # 춘천: POP 80, 혼잡 2.6배, 거리 약 75km -> 100-48-64-7.5 = -19.5 -> 0점
    assert by_id["sample-002"]["pop"] == 80
    assert by_id["sample-002"]["congestionMultiple"] == 2.6
    assert by_id["sample-002"]["matchLevel"] == "exact"
    assert by_id["sample-002"]["score"] == 0.0
    # 여수: POP 0, 혼잡 0.9배, 거리 약 318km -> 100-0-0-31.8 = 68.2
    assert by_id["sample-006"]["pop"] == 0
    assert by_id["sample-006"]["congestionMultiple"] == 0.9
    assert by_id["sample-006"]["score"] == 68.2
    # 점수 내림차순 정렬
    scores = [f["score"] for f in result["festivals"]]
    assert scores == sorted(scores, reverse=True)


def test_derive_weekend_pop_missing_flag():
    # 12/19 이후 개최 축제(전시)는 이번 주말 예보 범위를 벗어나 pop=None.
    regions = load_regions()
    result = derive(load_sample("festivals.json"), load_sample("weather.json"),
                    load_sample("congestion.json"), regions,
                    date(2026, 12, 9), (37.5665, 126.9780))
    by_id = {f["contentid"]: f for f in result["festivals"]}
    assert by_id["sample-003"]["pop"] is None
    assert by_id["sample-003"]["weatherMissing"] is True
    assert "예보 없음" in by_id["sample-003"]["scoreNote"]


def test_match_congestion_falls_back_to_sigungu():
    # 좌표가 관광지에서 멀면 시군구 평균으로 대체한다.
    rows = [{"lat": 37.5, "lon": 127.0, "lawd": "11680",
             "rates": {"20261212": 80.0}}]
    fest = {"mapy": 37.0, "mapx": 127.0, "lawd": "11680"}
    rate, level = match_congestion(fest, rows, "20261212")
    assert level == "sigungu"
    assert rate == 80.0


def test_match_congestion_none_when_no_data():
    rate, level = match_congestion(
        {"mapy": 37.0, "mapx": 127.0, "lawd": "99999"}, [], "20261212")
    assert (rate, level) == (None, "none")


def test_derive_sample_cli(tmp_path):
    out = tmp_path / "festivals.json"
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS / "derive.py"), "--sample",
         "--date", "20261209", "--out", str(out)],
        capture_output=True, text=True, cwd=ROOT)
    assert proc.returncode == 0, proc.stderr
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["meta"]["source"] == "sample"
    assert data["summary"]["total"] == 6
    assert data["meta"]["weekend"] == ["2026-12-12", "2026-12-13"]


def test_fetch_without_key_exits_zero(tmp_path):
    env = dict(**{k: v for k, v in __import__("os").environ.items()
                  if k != "DATA_GO_KR_KEY"})
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS / "fetch.py")],
        capture_output=True, text=True, cwd=ROOT, env=env)
    assert proc.returncode == 0
    assert "미등록" in proc.stderr or "미등록" in proc.stdout


def test_fetch_dry_run_calls_no_api():
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS / "fetch.py"), "--dry-run",
         "--date", "20261209"],
        capture_output=True, text=True, cwd=ROOT)
    assert proc.returncode == 0
    assert "searchFestival2" in proc.stdout
    assert "getVilageFcst" in proc.stdout
    assert "tatsCnctrRatedList" in proc.stdout
    assert "API 호출 없음" in proc.stdout
