# 상품 매칭과 최저 총액 검증

판매처에 표시된 이름으로 카탈로그의 제품을 찾는다. 가격은 제품 ID, 출시판, 용량, 도수, 빈티지, 배치, 캐스크, 병 수가 모두 같은 그룹 안에서만 비교한다. 예를 들어 700mL와 750mL는 같은 위스키라도 별도 견적이다. 병당 예산과 100mL 단가는 각각 계산한다.

## 혼동 사례

아래 금액은 재현용 입력이다. [자동 테스트](../tests/test_matching.py)와 [Chrome 검사](../tools/check_ui.py)는 임시 DB를 사용한다.

| 상황 | 확인할 결과 |
|---|---|
| 글렌피딕 12년 700mL 90,000원과 50mL 7,000원 | 700mL 선택 시 목록과 상세 모두 90,000원. 50mL로 바꿔야 7,000원 표시 |
| 글렌피딕 12년 같은 용량, 다른 병입판 Reserve 63,000원 | 출시판 전환 시에만 최저 총액과 정렬 위치가 바뀜 |
| 감홍로 360mL 키햐와 400mL 술담화 | 각 판매처의 등록 주소가 다른 규격에 붙으면 해당 행을 거절. 기존 DB에서 발견한 불일치는 현재 비교에서 제외 |
| 휘슬피그 10년 라이 #102222와 #102130 | 상대 캐스크의 이름·링크·캐스크 번호를 섞은 행은 거절. 목표가와 이력도 분리 |
| 독일 핀라간의 원문 상품명 끝 `52.5% 0,7l` | 원문명 전체를 인식하고 700mL와 52.5% 검사 |
| `70cl`, `0.7L`, `0,70L`, `７００ｍｌ` | 700mL와 일치. `750mL`, 선물세트, 용량이 두 번 붙은 이름은 해당 기본판으로 연결하지 않음 |
| 감홍로 40도라는 이름과 도수 43% | 이름에 명시한 도수와 입력값 불일치로 거절 |
| 같은 규격에 품절 1원, 배송 미확인 10원, 가상 100원, 운임 누락 200원과 유효한 90,000원 | 유효한 견적 1건. 90,000원이 최저 총액이며 나머지는 알림과 새 이력에서 제외 |
| 위 사례에서 유효한 견적 삭제 | 최저 총액 보류. 이전 관측일 가격은 이력에만 표시 |
| 해외 공개 페이지 품절과 같은 주소의 이전 배송대행 견적 | 유효한 최신 품절 관측이 있으면 해당 주소의 견적 보류. 다른 판매처의 견적 유지 |
| 같은 주소·판매처·지점·수령 방식·규격의 중복 행 | 관측일과 시각 우선. 같은 시점의 충돌은 품절·수령 불가, 미확인 순으로 보수적으로 판단 |

[검사 화면](matching.png)에서는 700mL 기본판을 선택했다. 화면의 판매처명과 가격은 테스트용이다.

## 바코드와 병입판

바코드로 등록된 후보를 찾고 라벨의 규격으로 병입판을 구분한다. 가령 같은 번호인 두 배치에 각각 91,000원과 65,000원을 넣어도 첫 배치에 표시되는 최저 총액은 91,000원이다. 사용자가 배치를 입력하지 않으면 해당 배치의 견적을 자동으로 채우지 않는다.

- [GS1의 검증 숫자와 저장 형식](https://ref.gs1.org/standards/genspecs/gscn/2024/GSCN-24-181-ID-Standard.pdf#page=25)에 맞춰 검증한 뒤 왼쪽에 0을 채운 14자리 문자열로 비교한다. 공백과 하이픈은 무시한다. 0으로만 된 값은 거절한다. 숫자가 유효해도 등록된 상품인지는 별도로 확인한다.
- [GS1 포장 표시 기준](https://www.gs1.org/docs/barcodes/GS1_General_Specifications.pdf#page=48)을 참고해 맨 앞자리가 0이 아닌 14자리 번호는 이 앱에서 조회만 허용한다. 첫 자리를 지워 한 병의 번호를 추정하지 않는다.
- 견적은 `gtin`, `gtin8`, `gtin12`, `gtin13`, `gtin14`, `ean`, `upc`, `barcode` 문자열을 읽는다. 다른 번호가 동시에 나오거나 규격이 맞지 않으면 해당 행을 제외한다. 등록된 Whiskybase ID가 있는 제품은 `whiskybase_id`에 `"WB273418"`이나 `"273418"`처럼 적을 수 있다.
- 공개 페이지의 본상품과 그 가격에 연결된 항목을 확인한다. 페이지의 추천 제품 번호나 판매처 내부 SKU는 연결 근거로 쓰지 않는다. 아래 상품의 공개 번호가 달라지면 자동 갱신을 보류한다.
- 연결을 직접 추가할 때는 생산자, 병 수, 용량을 대조한다. 직접 해제한 번호가 그 규격에 연결된 마지막 근거였다면 그 번호로 저장한 견적을 현재 비교에서 제외한다. 과거의 관측 이력은 보존한다.

2026-12-25에 등록 페이지 37개 중 국내 9개와 해외 26개를 읽었다. 아래 9개에서 본상품 번호를 확인했다. Whiskybase Shop의 글렌카담 #800060과 링크우드 #805406은 HTTP 404로 가격을 확인하지 못했다. 조회 실패는 품절과 구분한다.

| 판매처 | 병입판 | 판매처 표기 | 용도 |
|---|---|---|---|
| Whiskysite.nl | [글렌피딕 12년](https://www.whiskysite.nl/en/glenfiddich-12-years-old.html) | `5010327000176` | 한 병 후보 |
| Whiskysite.nl | [레드브레스트 루스타우](https://www.whiskysite.nl/en/redbreast-lustau-070-ltr-46.html) | `5011007015787` | 한 병 후보 |
| La Maison du Whisky | [킬호만 2016 #16/182](https://www.whisky.fr/kilchoman-10-ans-2016-caroni-rum-cask.html) | `5060210709570` | 한 병 후보 |
| La Maison du Whisky | [펜데린 2015 #S125](https://www.whisky.fr/penderyn-11-ans-2015-oloroso-sherry-cask.html) | `5011594004041` | 한 병 후보 |
| La Maison du Whisky | [글렌파클라스 2014 #1962](https://www.whisky.fr/glenfarclas-11-ans-2014-the-family-cask-1962-214.html) | `5018066250227` | 한 병 후보 |
| Whiskyzone | [핀라간 10년 독일 한정판](https://www.whiskyzone.de/finlaggan-10-jahre-ex-bourbon-single-cask-release-for-germany-2026) | `5024720321806` | 한 병 후보 |
| Whisky-Online Shop | [글렌드로낙 1992 #220](https://www.whisky-online.com/products/glendronach-1992-2018-26-year-old-single-cask-220-whisky-online-exclusive) | `5060399688567` | 한 병 후보 |
| Whisky-Online Shop | [휘슬피그 10년 #102222](https://www.whisky-online.com/products/whistlepig-rye-whiskey-single-barrel-102222-whisky-online-exclusive) | `851460002307` | 한 병 후보 |
| Whisky-Online Shop | [휘슬피그 10년 #102130](https://www.whisky-online.com/products/whistlepig-rye-whiskey-single-barrel-102130-whisky-online-exclusive) | `10851460002205` | 포장 단위 확인 필요 |

## 검증 도구

앱 설치 후 아래 명령으로 실행한다. [RapidFuzz 3.14.5](https://pypi.org/project/RapidFuzz/3.14.5/)와 [Hypothesis 6.168.5](https://pypi.org/project/hypothesis/6.168.5/)는 검사 전용이다. 각각 MIT와 MPL-2.0으로 배포된다. 설치 후 검사는 로컬에서 실행되며 시음 파일이나 사용자의 SQLite를 열지 않는다.

```powershell
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -p test_matching.py -v
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -p test_barcodes.py -v
uv pip install --python .venv/Scripts/python.exe --target .build/match-qa --cache-dir .build/uv-cache --only-binary :all: "hypothesis==6.168.5" "rapidfuzz==3.14.5"
$env:PYTHONPATH = (Resolve-Path -LiteralPath .build/match-qa).Path
.\.venv\Scripts\python.exe -X utf8 tools/check_matching.py
```

- [카탈로그 검사](../tools/check_matching.py)는 v0.11 기준 제품 41종의 한글명·원문명·별칭 99건을 확인하고 서로 다른 제품 820쌍을 비교한다. 한글명과 원문명 각각의 `fuzz.ratio` 중 큰 값을 사용한다. 휘슬피그 두 캐스크의 96.1점은 문자열 유사도다. 동일 상품일 확률이나 자동 병합 기준으로 사용하지 않는다.
- 등록된 자동 조회 URL 37건을 각 규격과 대조한다. 용량을 1mL 바꿨을 때도 거절되는지 확인한다. 이 검사는 로컬 목록을 사용하므로 당일 재고나 실제 판매 페이지의 정상 작동을 보장하지 않는다.
- [Hypothesis](https://hypothesis.readthedocs.io/en/latest/quickstart.html)로 규격 차이, 재고·수령·비용, 단위 변환 세 가지를 각각 최대 200개 입력으로 검사한다. 견적 두 개의 순서를 뒤집었을 때도 최저 총액이 유지돼야 한다.
- 현재 앱이 아는 고정 주소만 규격 대조에 쓴다. URL의 조각 식별자와 `utm_` 항목을 무시하며 판매처의 상품 선택 매개변수는 유지한다. 미등록 주소의 실제 상품은 직접 확인해야 한다. 과거에 이미 저장한 이력과 발송된 알림은 수정하지 않는다.

## 확장 순서

| 순서 | 기능 | 첫 구현과 확인 기준 |
|---|---|---|
| 1 | 신상품과 용량별 옵션 분리 | [extruct](https://github.com/scrapinghub/extruct)로 공개 HTML에서 JSON-LD와 Microdata를 추출한다. [ProductGroup의 hasVariant](https://schema.org/ProductGroup)와 [Product의 GTIN](https://schema.org/Product)을 읽어 같은 페이지의 50mL, 700mL, 750mL 가격을 각 옵션에 연결한다. 옵션별 가격 연결이 모호하면 검토 목록에만 둔다. |
| 2 | 국내 동일 제품 확인 | 판매처별로 정확히 일치한 규격, 비슷한 후보, 조회 실패, 조회한 날짜를 표시한다. 캐스크와 빈티지가 다른 국내 제품을 발견해도 해외 후보를 숨기지 않는다. |
| 3 | 배대지 비용과 남은 예산 | 700mL 기준으로 실제 입력한 세금과 내륙 운임, 대행료를 차감해 허용 가능한 추가 비용을 표시한다. 주류 수령, 국제 운송, 세금이 미확인이면 참고 금액만 보여주고 목표가 알림은 보류한다. |
