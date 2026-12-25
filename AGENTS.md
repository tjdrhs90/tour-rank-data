# tour-rank-data — 이 레포에서 일하기 전에

지역 인기명소 앱(`apps/flutter-factory/apps/place_rank`)이 내려받는 정적 JSON 을 만드는 **공개** 저장소. GitHub Actions 가 매월 9~20일에 날마다 확인해 새 달이 나온 날 모아 `v1/` 을 갱신하고 GitHub Pages(`https://tjdrhs90.github.io/tour-rank-data/`)로 내보낸다. 공통 규칙은 `/Users/ssg/projects/CLAUDE.md`.

## 지킬 것
- **공개 저장소다.** 인증키는 GitHub Secrets `DATA_GO_KR_KEY` 에만 둔다. 파일·로그·커밋에 넣지 않고 요청 주소를 찍지 않는다(예외 메시지에도 주소가 들어 있다).
- 한도: API 마다 하루 1,000회, 몰아서 물으면 50회쯤에서 429(사유 23)로 한참 막힌다. 한 달치에 중심 252회 + 연관 500회 안팎이라 같은 날 두 달치 연관 자료는 빠듯하다. 간격(`Pace.gap`)을 줄이지 않는다.
- 자료는 매월 8일쯤 지난달 것이 나온다. 2024년 5월부터 있다.
- `rev` 는 발행 번호다. 앱은 `ym` 과 `rev` 를 함께 비교하므로, 같은 달을 고쳐 내도 이미 받은 앱이 다시 받는다.
- 지난달 기록이 없으면 그날은 그 달만 채우고 새 달은 다음 날 낸다.
- `v1/version.json` 은 항상 마지막에 쓴다. 검증에 걸리면 자료는 그대로 두고 `status.json` 만 남긴다.
- 형식(`SCHEMA`)을 올리면 이미 깔린 앱은 새 자료를 안 받는다. 앱의 `RegionRank.schema` 와 같이 올리고, 되도록 칸을 더하기만 한다(앱은 모르는 칸을 무시한다).
- 장소 id 는 원천 코드 앞 12자리다. 줄이거나 바꾸면 앱에 담아 둔 곳과 달별 순위가 끊긴다.
- 달별 순위 `h`: 숫자 = 순위, 0 = 순위 밖, null = 그 달 자료가 없음(모름).
- `status.json` 의 `unknown_regions` 에 코드가 나오면 행정구역이 바뀐 것이다. `regions.json` 을 고치고 앱의 `assets/data/regions.json` 도 맞춘다. 깔린 앱은 `feed.json` 의 `regions` 로 새 지역을 안다.
- 2026년 7월에 광주·전남이 합쳐져 코드가 12번대로 바뀌었다. `regions.json` 의 `old` 가 그 전 코드다(원천은 7월 자료부터 새 코드만 준다). 인천 네 구·화성 네 구는 쪼개진 것이라 옛 기록을 잇지 않는다.
- 채워 둔 지난 달: 202610(전부), 202609(관광지·숙소만). 더 채우려면 하루 두세 달씩 나눠서.
- 좌표·사진은 `scripts/enrich.py`. 맛집·카페 좌표는 상가 파일(data.go.kr 15083033, 분기마다 1·4·7·10월 말, 로그인 없이 받음, 350MB)을 `raw/shops.zip` 으로 두고 `--month <최근 달>` 을 로컬에서 돌리면 `coords.json` 에 쌓인다. Actions 에는 이 파일이 없어 새로 순위에 든 가게는 다음 분기까지 지도에 안 찍힐 수 있다.
- 사진 유형 3(변경 금지)은 앱에서 자르거나 글씨를 얹지 않는다. 유형을 모르는 사진은 넣지 않는다.
- 파일 칸의 뜻은 `region_file` 주석.
- 테스트: `../parking-data/.venv/bin/pytest -q`. 지난 달 채우기: `python scripts/build_data.py --backfill 202510 --hub-only`
