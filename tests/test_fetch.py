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
