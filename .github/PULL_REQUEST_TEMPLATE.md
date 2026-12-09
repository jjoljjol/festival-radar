# PR — <한 줄 요약>

<!--
이 템플릿은 스포크 레포의 .github/PULL_REQUEST_TEMPLATE.md 로 복사해 쓴다.
규약 원본: https://github.com/jjoljjol/jjoljjol-agent-cowork/blob/main/ORCHESTRATION.md
상태의 진실은 PR이 아니라 허브 이슈의 마지막 코멘트다. PR은 증거를 담는 곳이다.
-->

## 연결

| 항목 | 값 |
|---|---|
| 허브 이슈 | `jjoljjol/jjoljjol-agent-cowork#<번호>` |
| 브랜치 | `<muse/... / freebuff/... / buffy/...>` |
| 기준 SHA (`main`) | `<sha>` |
| 작성자 | <Muse.ai / Freebuff / Buffy / 파티글> |

## 무엇을 바꿨나

- <변경 1 — 파일/모듈>
- <변경 2>

## 완료 기준 대응

| 이슈의 완료 기준 | 이 PR에서 | 증거 |
|---|---|---|
| <기준 1> | 충족 | `<테스트 이름 / 명령>` |
| <기준 2> | 미검증 | <이유 + 누가 확인할지> |

## 검증 (직접 돌린 것)

```bash
# 명령어와 결과를 그대로
flutter analyze        # → No issues found!
flutter test           # → 12/12 passed
```

- CI run: <URL>
- 실기기 / 에뮬레이터: <기기명, 확인한 동작>

## 인계서

- [ ] `HANDOFF.md` 규격(templates/HANDOFF.md)을 PR 본문 또는 브랜치에 채웠다
- [ ] "검증하지 못한 항목 + 이유"를 비워두지 않았다

## 보안 셀프 체크

- [ ] `gitleaks` 통과 (CI green)
- [ ] 키·토큰·`key.properties`·`.jks`·`google-services.json`이 diff에 없다
- [ ] 로그·스크린샷에 비밀값이 찍히지 않았다
- [ ] 건드린 비밀파일 **이름만** 아래에 적었다: <없음 / ...>

## 리뷰어 체크 (리뷰어가 채운다)

- [ ] CI green (run URL 확인)
- [ ] diff가 이슈의 파일 소유 범위 안에 있다
- [ ] 완료 기준과 동작이 1:1 대응한다
- [ ] 미검증 항목이 숨겨지지 않았다
- [ ] **작성자가 아님을 확인** — 머지는 리뷰어가 한다

## 되돌리기

```bash
git revert <sha>
```
