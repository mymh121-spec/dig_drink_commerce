# 한 병 · dig_drink_commerce

**v0.5.0** &nbsp; 시음 기록에서 다음에 마셔 볼 술을 고르고, 같은 출시판 한 병의 국내 픽업가와 해외 직배송 예상 비용을 비교하는 로컬 앱이다. 기본 기능에는 계정이나 LLM 키가 필요 없다.

[개발 내역과 검증 기준](docs/DEVELOPMENT_PLAN.md) · [시음 메모 예제](examples/tasting.md) · [견적 예제](examples/offers.json) · [연결한 원본 커밋](sources.lock.json)

![가상 메모와 판매처 참고 자료를 표시한 PC 화면](docs/desktop.png)

## 실행

Windows에서 Git, Python 3.10 이상, uv 0.12.x를 준비한 뒤 **`Start.cmd`**를 실행한다. 처음에는 고정된 두 원본 커밋에서 패키지를 빌드한다. 브라우저에서 앱을 쓰는 동안 실행 창을 열어 두고, 종료할 때 창에서 Ctrl+C를 누른다. 앱은 PC 내부 주소 `127.0.0.1`에서만 요청을 받는다.

```powershell
git clone https://github.com/mymh121-spec/dig_drink_commerce.git
cd dig_drink_commerce
python.exe -X utf8 tools/bootstrap.py --fetch
.\.venv\Scripts\python.exe -X utf8 -m dig_drink_commerce --ui
```

코드를 수정했거나 다른 버전에서 업데이트했으면 설치 명령을 다시 실행한다. 지정한 Git 객체가 형제 저장소 또는 `.sources/`에 있으면 `--fetch` 없이도 설치된다. macOS와 Linux에서는 설치에 `python3 tools/bootstrap.py --fetch`, 실행에 `.venv/bin/python -m dig_drink_commerce --ui`를 사용한다. 검증 환경은 Windows와 Python 3.10.8, uv 0.12.13, Chrome이다.

## 첫 번째 비교

1. **시음 메모 열기**에서 [가상 기록](examples/tasting.md)이나 직접 적은 TXT·Markdown을 선택한다. 미리 보기에서 중복 수와 제품 연결을 확인하고 잘못 연결된 제품을 변경한다. 적용 전까지 기존 추천을 유지한다.
2. **오늘의 추천**에서 추천 이유로 쓰인 문장과 제품 설명을 대조한다. 긍정적인 기록이 없으면 전체 제품에서 직접 선택한다. 카탈로그는 원본 16종과 [글렌피딕 12년](https://shop.us.glenfiddich.com/products/glenfiddich-12-year-old) 1종으로 시작한다.
3. **가격·환율 갱신**을 누르거나 **견적 가져오기**에서 JSON 파일을 선택한다. 금액을 펼쳐 비용과 출처를 본다. 해외 상품은 판매처 링크에서 한국 배송 조건을 확인한 다음 **확인한 가격 입력**으로 저장한다. 현재 자동 주문·결제는 지원하지 않는다.
4. **목표가 설정**에서 한 병 예산과 별개로 알림 금액을 정한다. 확인된 총액이 기준 이하면 앱 안에 한 번 표시한다. 관심 해제는 0원을 입력한다. 재등록하거나 목표 금액을 바꾸면 다시 확인한다. 갱신은 앱을 사용하면서 직접 실행한다. 앱이 꺼져 있는 동안에는 조회하지 않는다.
5. 마신 뒤 **시음 추가**에서 좋았던 향과 아쉬운 점을 따로 기록한다. 시음 기록 탭에서 정정하거나 재시음을 추가할 수 있다. 구매처 방문만으로 시음한 제품으로 분류하지 않는다.

## 판매처와 환율 범위

**2026-12-21 검증** · 국내 공개 상품 페이지 3건, 해외 수동 확인 3건. 링크에 표시되는 매장과 가격은 달라질 수 있다. 처음 표시되는 참고 자료에는 예산 판정이나 알림을 적용하지 않는다.

| 고정 규격 | 국내 지점 표시가 갱신 | 해외 상품가 확인 및 수동 입력 |
|---|---|---|
| 탐나불린 셰리 캐스크 700mL 40% | [데일리샷](https://dailyshot.co/m/item/4330) | [Passion for Whisky](https://www.passionforwhisky.com/en/whisky/scotch-whisky/single-malt-whisky/speyside/tamnavulin-whisky-distillery/41262-tamnavulin-sherry-cask-edition.html) |
| 레드브레스트 루스타우 700mL 46% | [데일리샷](https://dailyshot.co/m/item/28963) | [The Whisky Shop](https://www.whiskyshop.com/redbreast-lustau) |
| 글렌피딕 12년 700mL 40% | [데일리샷](https://dailyshot.co/m/item/2329?item=303432) | [Passion for Whisky](https://www.passionforwhisky.com/en/whisky/scotch-whisky/single-malt-whisky/speyside/glenfiddich-whisky-distillery/40543-glenfiddich-12-years-our-original-twelve.html) |

- 데일리샷 상세 페이지에서 제품명·용량·도수·지점 표시가를 대조한다. 전국 최저가와 카드 혜택가는 제외한다. 화면 구조가 바뀌거나 조회에 실패하면 해당 지점의 이전 값은 참고용으로만 남긴다.
- 해외 두 판매처는 자동 조회 시 HTTP 403을 반환했다. 공개 페이지의 표시 가격은 참고용이다. 제품별 한국 직배송 여부, 배송비, 세금과 수수료는 사용자가 확인해 입력한다. 미확인 항목에 0원을 자동으로 넣지 않는다.
- FCC에서 [Frankfurter](https://api.frankfurter.dev/v1/latest?base=KRW&symbols=EUR,GBP,USD,JPY)와 [한국은행 ECOS](https://ecos.bok.or.kr/)를 차례로 사용한다. USD·EUR·GBP·JPY 각각 **1단위당 원화**를 기준일과 함께 표시한다. 갱신 실패나 7일이 지난 환율은 비교에서 제외한다. 직접 입력한 환율을 우선한다.

## 내 기록과 견적 작성

- Markdown은 `## 2026년 1월 3일 · 제품명` 다음 줄에 시음 본문을 쓴다. TXT는 파일 이름을 제품명으로 사용한다. `제품명_260103_183000.txt`처럼 날짜를 넣을 수 있다. `notes.txt`는 첫 줄을 제품명으로 읽는다. UTF-8, UTF-16 BOM, CP949를 지원한다.
- 견적은 [예제](examples/offers.json)와 같은 UTF-8 JSON 배열로 작성한다. `sample: true`인 가상 자료는 이력과 알림에서 제외한다. 예제는 고정 날짜를 사용하므로 유효기간 이후에는 참고용으로만 표시된다. 실제 견적은 날짜와 출처를 직접 확인한 후 `sample`을 뺀다.
- `catalog_id`와 `edition`, `ml`, `abv_tenths`, `bottles`를 확인한다. 46%는 460이다. 해당 시 `vintage`, `batch`, `cask`를 추가한다. `confirmed`는 규격을 확인한 경우에만 true로 설정한다. 묶음이나 출시판 미상은 보류한다.
- `price`와 `shipping`은 같은 통화, `extras_krw`는 원화 정수다. 부대비용이 이미 포함됐다면 `included`를 true로 설정한다. `available`과 `korea_delivery_or_pickup` 모두 true일 때만 금액을 비교한다. `observed`는 확인일, `checked_at`은 선택 사항인 시간대 포함 ISO 시각이다. `valid_days`는 0~30일이며 기본 7일이다.
- 입력 오류가 있는 행은 번호와 필드명을 표시한다. 유효한 행은 계속 비교한다. 직접 입력한 지점별 견적은 저장하고, 파일 견적은 해당 세션에 반영한다. 유효한 실제 가격 관측 내역과 목표가 도달 기록은 로컬 DB에 남는다.

## 데이터 보관

선택한 메모는 현재 서버 프로세스의 메모리에서만 읽는다. 같은 주소를 연 로컬 탭들은 세션을 공유한다. 갱신 요청은 고정한 상품 주소 3개와 환율에만 사용한다. 입력한 판매처 주소는 사용자가 링크를 열 때만 브라우저에서 방문한다.

Windows 저장 위치는 `%LOCALAPPDATA%\dig_drink_commerce\private.sqlite3`다. 직접 입력한 시음 평가와 정정 이력, 견적·가격 이력, 관심 목록과 알림, 마지막 환율을 평문 SQLite에 저장한다. 기존 dig_drink DB는 수정하지 않는다. 테스트할 때는 `--db`로 별도 파일을 지정한다. 개인 메모와 DB를 공개 저장소 밖에 둔다.

## 터미널과 테스트

```powershell
# 처음 제공한 가상 견적 데모
.\.venv\Scripts\python.exe -X utf8 -m dig_drink_commerce --budget 150000

# 시음 파일과 견적 파일로 추천 및 비교
.\.venv\Scripts\python.exe -X utf8 -m dig_drink_commerce --journal examples/tasting.md --offers examples/offers.json --price-order

# 참고 자료 확인 또는 공개 가격과 환율 조회
.\.venv\Scripts\python.exe -X utf8 -m dig_drink_commerce --market
.\.venv\Scripts\python.exe -X utf8 -m dig_drink_commerce --refresh

# 공개 사이트에 연결하지 않는 테스트
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -v
```

터미널 실행은 `--db`를 지정하지 않으면 메모리 DB를 사용한다. [선택적 화면 테스트](tools/check_ui.py)는 Chrome과 Playwright가 필요하다. [설치 스크립트](tools/bootstrap.py)는 원본의 고정 커밋에서 필요한 모듈만 읽어 `ddc-drink-core`와 `ddc-fcc-pricing`을 만들고 이 앱과 함께 설치한다. 원본 작업 폴더의 미커밋 변경 사항은 반영하지 않는다.
