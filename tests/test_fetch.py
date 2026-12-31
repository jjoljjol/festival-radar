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


def test_unwrap_accepts_kma_normal_service():
    """기상청 단기예보는 정상 코드 "00"(NORMAL_SERVICE)을 쓴다 — 예보를 버리면 안 된다."""
    kma = {"response": {"header": {"resultCode": "00", "resultMsg": "NORMAL_SERVICE"},
                        "body": {"items": {"item": [{"category": "POP", "fcstValue": "70"}]}}}}
    assert fetch._unwrap(kma, "getVilageFcst") == [{"category": "POP", "fcstValue": "70"}]
    # "00"을 성공으로 보더라도 다른 코드는 여전히 실패다.
    for code in ("0", "000", "03", "99"):
        try:
            fetch._unwrap({"response": {"header": {"resultCode": code}}}, "op")
            raise AssertionError(f"expected RuntimeError for {code}")
        except RuntimeError:
            pass


def test_fetch_weather_with_kma_00_code(monkeypatch):
    """기상청 "00" 응답으로 fetch_weather가 일자 대표값(POP·TMP)을 채운다."""
    def fake_get_json(url, timeout=30):
        assert "getVilageFcst" in url
        return {"response": {"header": {"resultCode": "00", "resultMsg": "NORMAL_SERVICE"},
                             "body": {"items": {"item": [
            {"category": "POP", "fcstDate": "20261212", "fcstTime": "1500", "fcstValue": "70"},
            {"category": "PCP", "fcstDate": "20261212", "fcstTime": "1500", "fcstValue": "1.0mm"},
            {"category": "TMP", "fcstDate": "20261212", "fcstTime": "1500", "fcstValue": "9.0"},
            {"category": "TMP", "fcstDate": "20261212", "fcstTime": "0600", "fcstValue": "2.0"},
            {"category": "WSD", "fcstDate": "20261212", "fcstTime": "1500", "fcstValue": "3.5"},
            {"category": "POP", "fcstDate": "20261213", "fcstTime": "0900", "fcstValue": "20"},
        ]}}}}

    monkeypatch.setattr(fetch, "_get_json", fake_get_json)
    now = datetime(2026, 12, 9, 21, 0, tzinfo=KST)
    out = fetch.fetch_weather("dummy-key", {(60, 127)}, now)
    assert "60,127" in out
    days = out["60,127"]["days"]
    assert days["20261212"]["pop"] == 70.0
    assert days["20261212"]["tmp"] == 9.0
    assert days["20261212"]["wsd"] == 3.5
    assert days["20261213"]["pop"] == 20.0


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


def test_live_zero_festivals_api_exception_fails(monkeypatch, tmp_path, capsys):
    """live 모드에서 searchFestival2 예외로 0건이면 실패하고 원인을 구분해 남긴다."""
    key = "SECRET-KEY-SHOULD-NOT-LEAK"
    out = tmp_path / "fetched.json"
    monkeypatch.setenv("DATA_GO_KR_KEY", key)
    monkeypatch.setattr(sys, "argv", ["fetch.py", "--out", str(out)])

    def boom(url, timeout=30):
        raise RuntimeError(f"boom {url}?serviceKey={key}")

    monkeypatch.setattr(fetch, "_get_json", boom)
    rc = fetch.main()
    captured = capsys.readouterr()
    assert rc != 0
    assert "API_EXCEPTION" in captured.err
    assert key not in captured.out and key not in captured.err
    assert not out.exists()


def test_live_zero_festivals_no_items_fails(monkeypatch, tmp_path, capsys):
    """live 모드에서 API 예외 없이 0건이면 실패하고 원인(NO_ITEMS)을 남긴다."""
    key = "SECRET-KEY-SHOULD-NOT-LEAK"
    out = tmp_path / "fetched.json"
    monkeypatch.setenv("DATA_GO_KR_KEY", key)
    monkeypatch.setattr(sys, "argv", ["fetch.py", "--out", str(out)])

    def empty(url, timeout=30):
        return {"response": {"header": {"resultCode": "0000"},
                             "body": {"items": "", "totalCount": 0}}}

    monkeypatch.setattr(fetch, "_get_json", empty)
    rc = fetch.main()
    captured = capsys.readouterr()
    assert rc != 0
    assert "NO_ITEMS" in captured.err
    assert "API_EXCEPTION" not in captured.err
    assert key not in captured.out and key not in captured.err
    assert not out.exists()


def test_live_with_festivals_passes(monkeypatch, tmp_path, capsys):
    """live 모드에서 정상 건수가 있으면 통과한다."""
    key = "dummy-key"
    out = tmp_path / "fetched.json"
    monkeypatch.setenv("DATA_GO_KR_KEY", key)
    monkeypatch.setattr(sys, "argv", ["fetch.py", "--out", str(out)])
    festival = {"contentid": "1", "title": "축제1",
                "eventstartdate": "20261212", "eventenddate": "20261213",
                "mapx": "126.98", "mapy": "37.56"}
    monkeypatch.setattr(fetch, "fetch_festivals", lambda k, b: [festival])
    monkeypatch.setattr(fetch, "fetch_details", lambda *a, **kw: None)
    monkeypatch.setattr(fetch, "fetch_weather", lambda *a, **kw: {})
    monkeypatch.setattr(fetch, "fetch_concentration", lambda *a, **kw: {})
    rc = fetch.main()
    assert rc == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["mode"] == "live"
    assert len(data["festivals"]) == 1


def test_sample_zero_festivals_passes(monkeypatch, tmp_path):
    """sample 모드는 0건이어도 기존대로 통과한다."""
    out = tmp_path / "fetched.json"
    monkeypatch.delenv("DATA_GO_KR_KEY", raising=False)
    monkeypatch.setattr(sys, "argv", ["fetch.py", "--out", str(out)])
    monkeypatch.setattr(fetch, "load_sample", lambda root: {
        "mode": "sample", "festivals": [], "weather": {}, "concentration": {}})
    rc = fetch.main()
    assert rc == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["mode"] == "sample"
    assert data["festivals"] == []
