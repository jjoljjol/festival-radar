# Festival Radar (축제레이더)

> 이번 주말 전국 축제 중, 비 안 오고 안 붐비는 곳만 골라 주는 정적 PWA.
> A static PWA that picks this weekend's festivals across Korea — no rain, no crowds.

- **Site:** https://jjoljjol.github.io/festival-radar/
- **Data:** Korea Tourism Organization (KorService2 festival info + tourist-concentration 30-day forecast) · Korea Meteorological Administration (short-term forecast) — all 공공누리 Type 1 (attribution, commercial use allowed)
- **Deploy:** GitHub Pages via GitHub Actions (daily snapshot, KST 06:00)

## How it works

Every morning (KST 06:00) a scheduled workflow fetches public data, derives a
snapshot, and deploys the static site — no commit, no server, no browser-side
API calls.

1. `scripts/fetch.py` — festival info (next 3 months), grid forecast (POP/PCP/TMP/WSD),
   and 30-day concentration forecast. Raw responses are cached under `data/raw/`
   (never committed). On failure it keeps the previous snapshot and logs a warning.
2. `scripts/derive.py` — corrects legal-dong 5-digit codes against the KTO code table
   (`data/regions.json`), converts coordinates to KMA grid cells, joins the
   concentration forecast (nearest spot within 3 km, else sigungu average), and
   computes AIorSI's own score as a separate field (`score` / `scoreNote`).
3. `templates/` — static PWA (index, app, styles, manifest, service worker) plus
   `/sources`, `/disclaimer`, `/privacy` pages. Served with `data/snapshot.json`.

### Score (AIorSI's own formula — not an official value)

```
score = 100 − 0.6 × POP − 40 × max(0, congestionMultiplier − 1) − 0.1 × distanceKm
```

- `congestionMultiplier` = concentration rate / 50 (rate 50 = 1.0× baseline, AIorSI definition)
- PM10 term is **0 in the MVP** and explicitly marked "미포함" (not included)
- Drop rules: POP ≥ 70 (unless indoor) → "rain"; multiplier ≥ 1.5 → "crowd"

### API key

`DATA_GO_KR_KEY` is read **only** from the environment (GitHub secret in CI).
**Do not create or share the key here** — the build succeeds without it, using
sample data (`data/sample/*.json`) and showing a "샘플 데이터" banner on screen.
Sample data is never presented as real data.

## Local development

```bash
python3 scripts/fetch.py --dry-run        # plan only, no network
python3 scripts/fetch.py --out data/fetched.json   # sample mode without a key
python3 scripts/derive.py --sample --out data/snapshot.json
python3 -m pytest tests/ -q
python3 -m http.server --directory _site   # after assembling _site (see workflow)
```

Grid conversion is verified against the KMA published table (Seoul 60,127;
Busan 98,76; Gangwon 73,134; Jeju 52,38). Ulleungdo/Dokdo values are
formula-derived only (no published grid values found) — see `tests/test_derive.py`.

## Legal pages

- `/sources/` — data sources, base times, providers, 공공누리 types
- `/disclaimer/` — schedule/cancellation follows local-government notice; forecast
  accuracy limits; concentration is a prediction
- `/privacy/` — no data collected; location only for on-device distance ranking

---

# 축제레이더 (Festival Radar)

이번 주말 전국 축제 중, 비 안 오고 안 붐비는 곳만 골라 주는 정적 PWA.

- 데이터: 한국관광공사 국문 관광정보 · 기상청 단기예보 · 한국관광공사 관광지 집중률 예측 (모두 공공누리 1유형)
- 배포: GitHub Pages (GitHub Actions 빌드)
- 사이트: https://jjoljjol.github.io/festival-radar/

> 개발 중입니다. 데이터 출처·면책·개인정보 페이지는 사이트 안에 함께 게시합니다.
