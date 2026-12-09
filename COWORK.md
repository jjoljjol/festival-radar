# COWORK.md — 축제레이더 작업 규약 (허브 포인터)

> **이 파일은 규약이 아니다. 허브를 가리키는 포인터다.**
> 규약 원본은 허브 `jjoljjol/jjoljjol-agent-cowork`의 [`ORCHESTRATION.md`](https://github.com/jjoljjol/jjoljjol-agent-cowork/blob/main/ORCHESTRATION.md) 하나뿐이다. 이 레포에서 규칙을 복사하지 않는다(복제된 규칙은 갈라진다).

| 항목 | 값 |
|---|---|
| 규약 원본 | https://github.com/jjoljjol/jjoljjol-agent-cowork/blob/main/ORCHESTRATION.md |
| 태스크 보드 | https://github.com/jjoljjol/jjoljjol-agent-cowork/issues (Issue #1 = 전체 목차) |
| 이 레포 | `jjoljjol/festival-radar` (public) · 기본 브랜치 `main` |
| 공개 URL | https://jjoljjol.github.io/festival-radar/ |

## 이 레포에서 일하는 방법 (요약)

1. **이슈는 허브에서만 만든다.** 이 레포에는 이슈 보드를 만들지 않는다.
2. **브랜치**: `muse/<task-slug>`, `freebuff/<task-slug>`, `buffy/<task-slug>`. `main` 직접 push 금지.
3. **PR**: `templates/PULL_REQUEST_TEMPLATE.md` 그대로 + `HANDOFF.md` 작성. 작성자는 머지하지 않는다.
4. **비밀**: `.env`·`*.key`·`service-account*.json`·`DATA_GO_KR_KEY` 값은 커밋·로그·이슈·PR 어디에도 남기지 않는다.
5. **샘플 데이터**는 화면에 "샘플 데이터" 배너를 붙인다. 실데이터처럼 보이면 안 된다.
