"""pytest for scripts/fetch.py — 폴백·발표시각·응답 봉투."""
import json
import os
import subprocess
import sys
from datetime import date, datetime, timezone, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
os.chdir(ROOT)

import fetch  # noqa: E402

KST = timezone(timedelta(hours=9))


def test_latest_kma_base():
    # 발표 슬롯: 02·05·08·11·14·17·20·23 (+10분)
    assert fetch.latest_kma_base(datetime(2026, 12, 9, 6, 0, tzinfo=KST)) == ("20261209", "0500")
    assert fetch.latest_kma_base(datetime(2026, 12, 9, 2, 15, tzinfo=KST)) == ("20261209", "0200")
    assert fetch.latest_kma_base(datetime(2026, 12, 9, 2, 5, tzinfo=KST)) == ("20261208", "2300")
    assert fetch.latest_kma_base(datetime(2026, 12, 9, 23, 30, tzinfo=KST)) == ("20261209", "2300")
    assert fetch.latest_kma_base(datetime(2026, 12, 9, 0, 30, tzinfo=KST)) == ("20261208", "2300")


def test_unwrap_envelope():
    ok = {"response": {"header": {"resultCode": "0000"},
                       "body": {"items": {"item": {"a": 1}}, "totalCount": 1}}}
    assert fetch._unwrap(ok, "op") == [{"a": 1}]
    ok2 = {"response": {"header": {"resultCode": "0000"},
                        "body": {"items": {"item": [{"a": 1}, {"a": 2}]}, "totalCount": 2}}}
    assert len(fetch._unwrap(ok2, "op")) == 2
    bad = {"response": {"header": {"resultCode": "99", "resultMsg": "NO_DATA"}}}
    try:
        fetch._unwrap(bad, "op")
        raise AssertionError("expected RuntimeError")
    except RuntimeError as exc:
        assert "99" in str(exc)


def test_dry_run_no_network(tmp_path):
    """--dry-run은 네트워크 없이 끝나고 키 상태를 출력한다."""
    out = tmp_path / "fetched.json"
    env = dict(os.environ)
    env.pop("DATA_GO_KR_KEY", None)
    r = subprocess.run([sys.executable, "scripts/fetch.py", "--dry-run",
                        "--out", str(out)],
                       capture_output=True, text=True, env=env, cwd=ROOT)
    assert r.returncode == 0
    assert "sample mode" in r.stdout
    assert not out.exists()


def test_fetch_festivals_api_error_returns_empty(monkeypatch, capsys):
    """페이지 호출이 예외로 죽어도 예외를 밖으로 던지지 않고 경고만 남긴다."""
    def boom(*args, **kwargs):
        raise RuntimeError("9999 SERVICE ERROR")

    monkeypatch.setattr(fetch, "_get_json", boom)
    out = fetch.fetch_festivals("dummy-key", date(2026, 12, 9))
    assert out == []
    err = capsys.readouterr().err
    assert "WARN" in err and "searchFestival2" in err


def test_fetch_festivals_keeps_earlier_pages(monkeypatch, capsys):
    """앞 페이지는 살리고 실패한 페이지에서만 멈취는지."""
    def item(i):
        return {"contentid": str(i), "title": f"축제{i}",
                "eventstartdate": "20261212", "eventenddate": "20261213"}

    def fake_get_json(url, timeout=30):
        if "pageNo=1" in url:
            return {"response": {"header": {"resultCode": "0000"},
                                "body": {"items": {"item": [item(i) for i in range(1000)]},
                                         "totalCount": 2000}}}
        raise RuntimeError("500 INTERNAL")

    monkeypatch.setattr(fetch, "_get_json", fake_get_json)
    out = fetch.fetch_festivals("dummy-key", date(2026, 12, 9))
    assert len(out) == 1000
    assert "WARN" in capsys.readouterr().err


def _load_regions():
    with open(os.path.join(ROOT, "data", "regions.json"), encoding="utf-8") as fh:
        return json.load(fh)


def _festival_lodong(i, regn, signgu):
    """KorService2 실제 응답 형태: areacode/sigungucode 없이 lDong*만."""
    return {"contentid": str(i), "title": f"축제{i}",
            "eventstartdate": "20261212", "eventenddate": "20261213",
            "mapx": "126.9800", "mapy": "37.5636",
            "lDongRegnCd": regn, "lDongSignguCd": signgu}


def test_collect_codes5_areacode_path_unchanged():
    """areacode/sigungucode가 있는 응답은 기존 보정표 경로 그대로."""
    regions = _load_regions()
    codes5 = fetch.collect_codes5(regions, [
        {"areacode": "1", "sigungucode": "1"},
        {"areacode": "6", "sigungucode": "1"},
    ])
    assert codes5 == {"11110", "26110"}


def test_collect_codes5_falls_back_to_lodong():
    """areacode가 비어 있고 lDong*만 있어도 5자리를 만든다."""
    regions = _load_regions()
    codes5 = fetch.collect_codes5(regions, [
        _festival_lodong(1, "11", "110"),     # 3자리 시군구
        _festival_lodong(2, "26", "110"),
        _festival_lodong(3, "11", "11110"),   # 5자리 시군구
        _festival_lodong(4, "", "110"),       # 시도 없음 -> 무시
    ])
    assert codes5 == {"11110", "26110"}


def test_fetch_festivals_lodong_reaches_concentration_codes(monkeypatch):
    """회귀 방지: 실제 응답 형태(lDong*)로 수집해도 sigungu 집합이 0이 아니다."""
    def fake_get_json(url, timeout=30):
        return {"response": {"header": {"resultCode": "0000"},
                            "body": {"items": {"item": [
                                _festival_lodong(1, "11", "110"),
                                _festival_lodong(2, "26", "110"),
                            ]}, "totalCount": 2}}}

    monkeypatch.setattr(fetch, "_get_json", fake_get_json)
    festivals = fetch.fetch_festivals("dummy-key", date(2026, 12, 9))
    codes5 = fetch.collect_codes5(_load_regions(), festivals)
    assert len(festivals) == 2
    assert codes5 == {"11110", "26110"}


def test_sample_mode_no_key(tmp_path):
    """키가 없으면 샘플 데이터로 유효한 fetched.json이 나온다."""
    out = tmp_path / "fetched.json"
    env = dict(os.environ)
    env.pop("DATA_GO_KR_KEY", None)
    r = subprocess.run([sys.executable, "scripts/fetch.py", "--out", str(out)],
                       capture_output=True, text=True, env=env, cwd=ROOT)
    assert r.returncode == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["mode"] == "sample"
    assert len(data["festivals"]) == 9
    assert "60,127" in data["weather"]
    assert "11110" in data["concentration"]
