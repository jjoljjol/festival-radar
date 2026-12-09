#!/usr/bin/env python3
"""make_regions.py — 법정동 보정표(data/regions.json) 전체 생성기.

두 API의 코드표를 이름으로 대조해 만든다:
  - KorService2 areaCode2: 관광공사 지역코드 (areacode / sigungucode + 이름)
  - KorService2 ldongCode2: 법정동 코드 (lDongRegnCd / lDongSignguCd + 이름)

ldongCode2가 시군구를 3자리로 주는 경우가 있어 시도 코드(앞 2자리)를 붙여
5자리(시도 2자리 + 시군구 3자리)를 만든다. 이름이 안 맞는 항목은
미매칭 목록으로 출력하고, 시드 표의 기존 항목은 유지한다.

실행:  DATA_GO_KR_KEY=<키> python scripts/make_regions.py
  키가 없으면 시드 표(data/regions.json)를 그대로 두고 끝낸다.
  키 값은 절대 출력·저장하지 않는다. 표준 라이브러리만 쓴다.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.parse
import urllib.request

BASE = "https://apis.data.go.kr/B551011/KorService2"
OUT = "data/regions.json"


def _get(key: str, operation: str, params: dict) -> list:
    q = {"serviceKey": key, "MobileOS": "ETC", "MobileApp": "FestivalRadar",
         "_type": "json", "numOfRows": 1000, "pageNo": 1, **params}
    url = f"{BASE}/{operation}?{urllib.parse.urlencode(q)}"
    req = urllib.request.Request(url, headers={"User-Agent": "FestivalRadar/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.load(resp)
    header = data.get("response", {}).get("header", {})
    if header.get("resultCode") != "0000":
        raise RuntimeError(f"{operation} {header.get('resultCode')}: {header.get('resultMsg')}")
    items = data.get("response", {}).get("body", {}).get("items", {}).get("item", [])
    if isinstance(items, dict):
        items = [items]
    return items


def _norm(name: str) -> str:
    """이름 정규화: 공백 제거. '서울특별시 종로구' -> '종로구' 비교용."""
    return "".join(str(name).split()).replace("특별시", "").replace("광역시", "")


def _pick(item: dict, *keys: str) -> str:
    for k in keys:
        v = item.get(k)
        if v is not None and str(v).strip() != "":
            return str(v).strip()
    return ""


def main() -> int:
    key = os.environ.get("DATA_GO_KR_KEY", "")
    if not key:
        print("[make_regions] DATA_GO_KR_KEY 없음 — 시드 표를 그대로 둡니다.",
              file=sys.stderr)
        return 0

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    os.chdir(root)

    # 1) 관광공사 시도 + 시군구 (이름 포함)
    areas = _get(key, "areaCode2", {})
    kto_sigungu: dict[str, str] = {}   # "areacode:sigungucode" -> 이름
    for a in areas:
        acode = _pick(a, "code")
        if not acode:
            continue
        for s in _get(key, "areaCode2", {"areaCode": acode}):
            scode = _pick(s, "code")
            sname = _pick(s, "name")
            if scode and sname:
                kto_sigungu[f"{acode}:{scode}"] = sname

    # 2) 법정동 코드 (이름 포함)
    ldong = _get(key, "ldongCode2", {})
    ldong_by_name: dict[str, str] = {}  # 정규화 이름 -> 5자리 코드
    for it in ldong:
        regn = _pick(it, "lDongRegnCd")
        sig = _pick(it, "lDongSignguCd")
        name = _pick(it, "lDongSignguNm", "lDongRegnNm")
        if len(regn) >= 2 and len(sig) == 3 and name:
            ldong_by_name[_norm(name)] = regn[:2] + sig

    # 3) 이름 대조로 매핑
    with open(OUT, encoding="utf-8") as fh:
        table = json.load(fh)
    matched = dict(table.get("sigungu", {}))
    names = dict(table.get("sigunguNames", {}))
    unmatched: list[str] = []
    for kto_key, kto_name in sorted(kto_sigungu.items()):
        code5 = ldong_by_name.get(_norm(kto_name))
        if code5:
            matched[kto_key] = code5
            names[kto_key] = kto_name
        else:
            unmatched.append(f"{kto_key} {kto_name}")
    table["sigungu"] = matched
    table["sigunguNames"] = names
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(table, fh, ensure_ascii=False, indent=2)

    print(f"[make_regions] KTO 시군구 {len(kto_sigungu)}건, 법정동 {len(ldong_by_name)}건, "
          f"매핑 {len(matched)}건, 미매칭 {len(unmatched)}건", file=sys.stderr)
    for u in unmatched[:50]:
        print(f"[make_regions] UNMATCHED: {u}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
