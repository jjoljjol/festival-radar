# HANDOFF — 기상청 `resultCode "00"` 핫픽스 (예보 0건 버그)

| 항목 | 값 |
|---|---|
| 이슈 | `jjoljjol/jjoljjol-agent-cowork#11` `[Task] web: 축제레이더(Festival Radar) MVP` |
| 저장소 | `jjoljjol/festival-radar` |
| 브랜치 | `partygeul/fix-kma-resultcode` |
| 기준 커밋 SHA | `ef984d1365516345f3bd0d296367984dedd4935f` (`main`) |
| 작성자 | 파티글 (종봉님 직접 지시 핫픽스 — 2026-12-09 21:38 KST "니가 수정해") |
| 작성 시각 (KST) | `2026-12-09 22:00 KST` |
| 다음 담당 | 파티글 (머지 후 스냅샷 재실행·라이브 검증) → Buffy (지역코드·0점 정책) |

## 1. 완료 기준 (이슈 원문)

> 「축제레이더」 — *"이번 주말 전국 축제 중, 비 안 오고 안 붐비는 곳만"* — 를 `jjoljjol/festival-radar` 공개 레포 + GitHub Pages 정적 PWA로 런칭한다.

- [x] 기상청 단기예보가 정상 응답(`"00"`)일 때 예보 값이 스냅샷에 반영된다
- [x] `POP ≥ 70` 탈락 규칙이 실제 값으로 동작한다 (재실행 검증은 머지 후)

## 2. 지금 상태 (한 문단)

라이브 스냅샷은 실데이터(`isSample: false`, 축제 34건)로 떠 있지만 **모든 카드의 날씨가 비어 있었다**(`pop: null`, 점수 전부 100). 원인은 `scripts/fetch.py`의 `_unwrap()`이 정상 코드를 `"0000"`만 허용한 것 — 관광공사(`KorService2`)는 `"0000"`이지만 **기상청 `VilageFcstInfoService_2.0`은 `"00"`(NORMAL_SERVICE)** 이라, 예보는 정상 수신되고도 38개 셀 전부 `RuntimeError` → `continue`로 버려졌다(라이브 로그 `[fetch] weather: 0/38 cells`). `_unwrap`에 `OK_RESULT_CODES = ("0000", "00")`를 도입해 둘 다 성공으로 처리하도록 고쳤고, 회귀 테스트 2개를 추가했다. 변경 범위는 `scripts/fetch.py`(4줄)와 `tests/test_fetch.py`뿐이며, 파이프라인 구조·API 호출 방식은 그대로다.

## 3. 환경 / 도구 버전

| 항목 | 값 |
|---|---|
| 머신 | GitHub Actions `ubuntu-latest` (python 3.12) / 작업 공간 python3 |
| Flutter / Dart | 해당 없음 (웹 정적 사이트) |
| 기타 | Python 3.12, pytest |

## 4. 실행한 명령어와 결과

```bash
# 1) 전체 테스트 (핫픽스 적용 후)
python3 -m pytest tests/ -q
# 결과: 15 passed in 0.22s
```

```bash
# 2) 버그 재현 검증 — fetch.py만 되돌리고 같은 테스트 실행
git stash push -- scripts/fetch.py && python3 -m pytest tests/ -q
# 결과: 2 failed, 13 passed
#   FAILED test_unwrap_accepts_kma_normal_service - RuntimeError: getVilageFcst 00: NORMAL_SERVICE
#   FAILED test_fetch_weather_with_kma_00_code - AssertionError
#   ([fetch] weather: 0/1 cells)
# → 새 테스트가 실제 버그를 잡고, 수정이 그 실패를 없앤다.
```

**실패한 명령**: 없음

## 5. 검증하지 못한 항목 + 이유

| 못 한 것 | 이유 | 누가 어떻게 확인해야 하나 |
|---|---|---|
| 실 키로 예보 채워짐·강수 70% 탈락 동작 | 키는 Actions Secret에만 있고 로컬에 없다(키 미노출 규칙) | 파티글이 머지 후 `snapshot.yml` 재실행 → 라이브 `snapshot.json`에서 `weather.pop` 채워진 건수·`dropped.rain` 확인 |
| `areacode`/`sigungucode` 공백으로 인한 지역·집중률 0건 | 이 PR 범위 밖(별건) | Buffy: `KorService2` 지역코드 키(`lDongRegnCd`/`lDongSignguCd` 가능성) 확인 |
| 예보 전 0점 정책 | 이 PR 범위 밖 | Buffy |

## 6. 되돌리기

```bash
git revert <squash merge sha>
```
