# 한 병 · dig_drink_commerce

**v0.12.0** &nbsp; 시음 기록에서 다음에 마셔 볼 술을 고르고, 바코드나 제품명으로 같은 출시판 한 병을 찾아 국내 픽업·택배와 해외 직배송·배송대행 예상 비용을 비교하는 로컬 앱이다. 기본 기능에는 계정이나 LLM 키가 필요 없다.

[개발 내역과 검증 기준](docs/DEVELOPMENT_PLAN.md) · [시음 메모 예제](examples/tasting.md) · [견적 예제](examples/offers.json) · [연결한 원본 커밋](sources.lock.json)

![가상 메모와 판매처 참고 자료를 표시한 PC 화면](docs/desktop.png)

## 실행

Windows에서 Git, Python 3.10 이상, uv 0.12.x를 준비한 뒤 **`Start.cmd`**를 실행한다. 처음에는 고정된 두 원본 커밋에서 패키지를 빌드한다. 브라우저에서 앱을 쓰는 동안 실행 창을 열어 두고, 종료할 때 창에서 Ctrl+C를 누른다. 앱은 PC 내부 주소 `127.0.0.1`에서만 요청을 받는다.

```powershell
git clone https://github.com/mymh121-spec/dig_drink_commerce.git
cd dig_drink_commerce
python.exe -X utf8 tools/bootstrap.py --fetch --try-scan
.\.venv\Scripts\python.exe -X utf8 -m dig_drink_commerce --ui
```

코드를 수정했거나 다른 버전에서 업데이트했으면 설치 명령을 다시 실행한다. 지정한 Git 객체가 형제 저장소 또는 `.sources/`에 있으면 `--fetch` 없이도 설치된다. macOS와 Linux에서는 설치에 `python3 tools/bootstrap.py --fetch`, 실행에 `.venv/bin/python -m dig_drink_commerce --ui`를 사용한다. 검증 환경은 Windows와 Python 3.10.8, uv 0.12.13, Chrome이다.

## 바코드로 찾기

1. **바코드 찾기**를 열고 번호를 입력하거나 **사진 읽기**를 누른다. `5010327000176`은 글렌피딕 12년 700mL, `5060210709570`은 킬호만 2016 카로니 럼 캐스크 #16/182다.
2. 라벨에서 용량·도수·빈티지·배치·캐스크를 확인하고 맞는 후보를 선택한다. 여러 병입판이 같은 번호를 써도 각 규격의 가격과 목표가는 분리된다.
3. 미등록 번호는 창을 닫고 해당 제품의 규격을 선택한 뒤 **이 병의 바코드 관리**에서 연결한다. 등록 판매처가 없는 규격은 먼저 바코드 칸을 비우고 확인한 견적을 저장한다. 개인 연결은 이 PC에만 남는다.

![사진에서 킬호만 캐스크 후보를 찾은 화면](docs/gtin.png)

번호는 8·12·13·14자리를 지원한다. 사진은 EAN-8, EAN-13, UPC-A 중 하나를 담은 JPG·PNG·WebP 파일을 선택한다. 5MB 및 2천만 화소 이내에서 처리한다. 사진은 로컬 앱의 메모리에서 읽고 저장하거나 외부로 전송하지 않는다. 실시간 카메라와 세계 상품 DB 조회는 지원하지 않는다.

`Start.cmd`는 처음 설치하거나 버전을 변경할 때 [ZXing-C++](https://github.com/zxing-cpp/zxing-cpp/blob/master/wrappers/python/README.md)와 Pillow의 설치를 시도한다. 설치가 어려운 환경에서도 번호를 입력할 수 있다. 사진 기능 설치를 다시 시도하려면 앱을 닫고 `python.exe -X utf8 tools/bootstrap.py --try-scan`을 실행한다.

```powershell
.\.venv\Scripts\python.exe -X utf8 -m dig_drink_commerce --gtin 5010327000176
.\.venv\Scripts\python.exe -X utf8 -m dig_drink_commerce --gtin 5060210709570 --offers examples/barcode-offers.json
```

[등록 번호와 매칭 기준](docs/MATCHING.md#바코드와-병입판)에서 가격을 보류하는 조건을 확인할 수 있다. CLI에서 이 PC의 개인 연결까지 검색하려면 `--db`로 해당 SQLite 파일을 지정한다.

## Rust 엔진

`Start.cmd`는 처음 설치하거나 앱 버전이 바뀔 때 `cargo`와 `maturin`이 있으면 Rust 모듈도 빌드한다. 실행 중인 엔진은 화면 상단과 `--market` 출력에서 확인할 수 있다. 기본값 `DDC_ENGINE=auto`는 앱과 버전이 맞는 모듈을 불러오면 Rust로, 없으면 Python으로 실행한다. 어느 쪽이든 같은 시음 기록과 가격 이력을 쓴다.

Rust로 직접 설치하려면 [Rust 도구 체인](https://www.rust-lang.org/tools/install)과 [maturin](https://www.maturin.rs/) 1.10 이상 2 미만을 준비하고 앱을 종료한 뒤 아래 명령을 실행한다. 첫 빌드에는 의존성을 받을 인터넷 연결이 필요하다.

```powershell
python.exe -X utf8 tools/bootstrap.py --fetch --rust
$env:DDC_ENGINE = "rust"
.\.venv\Scripts\python.exe -X utf8 -m dig_drink_commerce --ui
```

`rust`로 지정하면 모듈을 불러올 수 없을 때 오류를 표시한다. 같은 창에서 `$env:DDC_ENGINE = "python"`으로 바꾸면 Python으로 실행한다. 앱 설치 후 Rust 코드만 수정했다면 `python.exe -X utf8 native/build.py`로 다시 빌드한다. [다섯 기능의 처리 범위와 성능 측정](docs/DEVELOPMENT_PLAN.md#v08-rust-엔진)을 참고한다.

## 첫 번째 비교

1. **시음 메모 열기**에서 [가상 기록](examples/tasting.md)이나 직접 적은 TXT·Markdown을 선택한다. 미리 보기에서 중복 수와 제품 연결을 확인하고 잘못 연결된 제품을 변경한다. 적용 전까지 기존 추천을 유지한다.
2. **오늘의 추천**에서 추천 이유로 쓰인 문장과 제품 설명을 대조한다. 긍정적인 기록이 없으면 전체 제품에서 직접 선택한다. 카탈로그는 원본 16종, [글렌피딕 12년](https://shop.us.glenfiddich.com/products/glenfiddich-12-year-old), 해외 탐색 24종으로 총 41종이다.
3. **가격·환율 갱신**을 누르거나 **견적 가져오기**에서 JSON 파일을 선택한다. 금액을 펼쳐 비용과 출처를 본다. 해외 상품은 판매처에서 수령 조건을 확인한 다음 배송 방식에 따라 비용을 입력한다. 현재 자동 주문·결제는 지원하지 않는다.
4. **목표가 설정**에서 한 병 예산과 별개로 알림 금액을 정한다. 확인된 총액이 기준 이하면 앱 안에 한 번 표시한다. 관심 해제는 0원을 입력한다. 재등록하거나 목표 금액을 바꾸면 다시 확인한다. 갱신은 앱을 사용하면서 직접 실행한다. 앱이 꺼져 있는 동안에는 조회하지 않는다.
5. 마신 뒤 **시음 추가**에서 좋았던 향과 아쉬운 점을 따로 기록한다. 시음 기록 탭에서 정정하거나 재시음을 추가할 수 있다. 구매처 방문만으로 시음한 제품으로 분류하지 않는다.

### 최저가가 어떤 병인지 확인하기

1. **한 병 가격 비교**에서 출시판을 고른다. 같은 제품명에 50mL, 700mL 등 여러 규격이 있으면 왼쪽에도 현재 선택한 출시판과 용량, 도수가 표시된다.
2. **최저 총액**에서 판매처와 비교 가능한 견적 수를 확인한다. 품절, 재고·배송 미확인, 비용 누락 등은 **비교 제외**에 표시한다. 해당 병에 유효한 견적이 없으면 **최저 총액 보류**로 남는다. 과거 최저가는 관측일과 함께 이력에 남는다.
3. **총액 낮은 순**은 선택한 규격의 유효한 총액으로 정렬한다. 판매처를 고르면 왼쪽은 그 판매처 기준이고 오른쪽은 동일 규격의 전체 판매처를 비교한다. **원화 상품가순**에서는 유효한 견적의 상품가를 사용한다. 유효한 견적이 없는 해외 제품은 품절이 확인되지 않은 공개 표시가로 살펴볼 수 있다. 이때 **참고**와 **총액 보류**를 함께 표시한다.

[병입판·용량 혼동 사례와 검증 방법](docs/MATCHING.md) · [테스트용 가격 비교 화면](docs/matching.png)

### 직구가 더 저렴한지 확인하기

**한 병 가격 비교**에서 같은 규격의 국내 원화 픽업·택배 최저 총액과 해외 직배송·배송대행 최저 총액의 차이를 표시한다. 직구에는 환산한 상품가·배송비와 입력한 부대비용, 자동 계산을 선택한 경우 예상 세금이 반영된다. 세금을 직접 입력할 때는 납부할 세액도 부대비용에 포함한다.

직구 총액을 아직 모르면 비교 기준이 되는 국내 최저 총액을 먼저 확인한다. 예를 들어 국내 총액이 8만 원이면 배송비와 세금까지 더한 직구 총액이 8만 원 미만일 때 직구가 유리하다. 품절이나 수령 미확인 등 총액이 보류된 견적은 차액 계산에서 제외한다. 가상 견적과 실제 견적은 서로 비교하지 않는다.

[가상 견적 예제](examples/matched-offers.json)의 경우 국내 최저 77,000원과 직구 92,200원을 비교한다. 해외 상품가 38달러와 배송비 15달러에 예시 환율 1,400원을 곱하고 세금을 포함한 부대비용 18,000원을 더한 값이다. 유효기간이 지난 예제를 다시 실험하려면 사본의 `observed`를 실험일로 바꾼다.

![가상 견적 세 건을 같은 규격으로 묶어 비교한 화면](docs/channel.png)

## 판매처와 환율 범위

**2026-12-21 조회 확인** · 국내 3개 판매처 9건, 해외 9개국 13개 판매처 28건을 자동 조회한다. 기존 해외 참고 자료 3건은 별도로 유지한다. 링크에 표시되는 매장과 가격은 달라질 수 있다. 처음 표시되는 참고 자료에는 예산 판정이나 알림을 적용하지 않는다.

### 해외 한정판과 독립병입

상단의 **해외 탐색**에서 시음 기록 없이 9개국 24종을 둘러볼 수 있다. **가격·환율 갱신**을 누르면 등록된 국내외 상품의 표시가와 재고를 읽는다. **판매 국가**는 판매처의 소재지를 뜻한다. 예를 들어 미국의 Single Cask Nation에서 파는 스코틀랜드 위스키는 미국 목록에 나온다. 병입 유형이나 판매처를 선택하고 제품명, 캐스크 번호, 향미로 검색할 수 있다.

- 해외 표시가에는 국제 운임과 한국 세금이 빠져 있으며, 현지 세금 포함 여부는 매장마다 다르다.
- 한 병 기본 예산은 **150만 원**이고 직접 바꿀 수 있다. **700mL · 총액 30만~150만원만**은 고정 구간이다. 선택한 규격의 최저 유효 총액이 구간 안에 있어야 표시된다. 처음에는 이 필터를 끄고 가격을 살펴본다.
- **국내 견적 없는 제품만**은 같은 규격에 실제로 등록된 국내 원화 픽업·택배 견적을 기준으로 삼는다. 국내 사이트 전체를 자동 검색하지 않으므로 국내 유통 여부와는 차이가 있다. 품절이나 기한 만료는 가격 비교에서 따로 표시한다.

![9개국 해외 탐색에서 현지 표시가와 원화 환산액을 함께 확인하는 화면](docs/releases.png)

#### 신규 판매처 8곳 · 700mL 14종

| 판매 국가 | 판매처 | 제품과 캐스크 | 도수 | 병입 수량 |
|---|---|---|---:|---:|
| 일본 | Shinanoya | [틸링 5년 레드와인 #29134](https://www.shinanoya-tokyo.jp/view/item/000000021308) | 62.2% | 282병 |
| 일본 | Shinanoya | [르 브뢰유 2020 시나노야](https://www.shinanoya-tokyo.jp/view/item/000000020608) | 50.5% | 미확인 |
| 대만 | Plus9 | [고마가타케 대만 한정 PX](https://www.plus9.tw/wine-detail/K01838) | 59% | 미확인 |
| 대만 | DJ9 | [아벨라워 14년 대만 한정 #32312](https://www.dj9.com.tw/products/%E4%BA%9E%E4%BC%AF%E6%A8%82-%E5%96%AE%E6%A1%B6%E9%9B%AA%E8%8E%89-14%E5%B9%B4-%E5%96%AE%E4%B8%80%E9%BA%A5%E8%8A%BD%E5%A8%81%E5%A3%AB%E5%BF%8C-%E5%8F%B0%E7%81%A3%E9%99%90%E5%AE%9A%E7%89%8832312-aberlour-14yo-single-cask-taiwan-exclusive-32312) | 61.3% | 666병 |
| 프랑스 | La Maison du Whisky | [킬호만 2016 카로니 럼 #16/182](https://www.whisky.fr/kilchoman-10-ans-2016-caroni-rum-cask.html) | 54.9% | 미확인 |
| 프랑스 | La Maison du Whisky | [펜데린 2015 올로로소 #S125](https://www.whisky.fr/penderyn-11-ans-2015-oloroso-sherry-cask.html) | 58.6% | 미확인 |
| 프랑스 | La Maison du Whisky | [글렌파클라스 2014 셰리 #1962](https://www.whisky.fr/glenfarclas-11-ans-2014-the-family-cask-1962-214.html) | 59.2% | 300병 |
| 미국 | Single Cask Nation | [글렌 엘긴 12년 SCN #807020](https://singlecasknation.com/products/glen-elgin-12-year-old) | 58% | 192병 |
| 미국 | Single Cask Nation | [글렌 모레이 13년 SCN #800452](https://singlecasknation.com/products/glen-moray-13-year-old-bourbon-barrel) | 58.2% | 174병 |
| 미국 | Single Cask Nation | [록 타운 10년 SCN #160098](https://singlecasknation.com/products/rock-town-10-year-old) | 63% | 181병 |
| 미국 | Single Cask Nation | [인치머린 17년 SCN #161004](https://singlecasknation.com/products/loch-lomond-inchmurrin-17yo-new-charred-oak-cask) | 57.5% | 202병 |
| 이탈리아 | Old Rum & More | [킬호만 이탈리아 메스칼 #741/2013](https://oldrumandmore.com/prodotto/kilchoman-beija-flor-single-mezcal-cask-finish-741-2013/) | 54.8% | 261병 |
| 스페인 | Destilerías Líber | [리베르 13년 그라나다 #104](https://tiendaliber.com/whisky/50-liber-single-malt-whisky-13-anos-700-ml-45.html) | 45% | 720병 |
| 독일 | Whiskyzone | [핀라간 10년 독일 한정 2026](https://www.whiskyzone.de/finlaggan-10-jahre-ex-bourbon-single-cask-release-for-germany-2026) | 52.5% | 미확인 |

- 프랑스는 [La Maison du Whisky 배송 안내](https://www.whisky.fr/en/dispatch-delivery)를 연결한다. 해당 병의 한국 배송 여부, 재고와 비용은 결제 전에 확인한다.
- 대만 2종은 **현지 문의**로 구분한다. 표시가만 환산하며 온라인 구매나 국내 수령이 가능하다고 가정하지 않는다.
- [Single Cask Nation의 미국 내 배송 정책](https://singlecasknation.com/policies/shipping-policy)처럼 배송 지역이 제한되거나 한국행 배송 여부가 불명확하면 **현지 판매**로 표시한다. 일본 틸링의 용량은 [Whiskybase 271772](https://www.whiskybase.com/whiskies/whisky/271772)와 대조했다.
- **배대지 견적 입력**은 사용자가 주류 취급과 한국행 배송 가능 여부를 확인한 경우에 쓴다. 판매가에 현지 세금과 내륙 운임을 더하고, 배송비에 국제 운임과 보험료를 입력한다. 세금과 대행료, 포장비 등은 원화로 합산한다. 자동 세금 계산은 한국 직배송에만 적용한다. 배대지 자동 배정이나 주문 기능은 없다.

#### 네덜란드·영국 10종

`102130`을 검색하면 휘슬피그 10년 두 병 중 52.5% 제품만 남는다. 2026-12-21 제품 선정 당시 데일리샷·키햐·술담화의 공개 검색 결과에서 아래 10종과 동일한 캐스크를 확인하지 못했다.

| 판매처 | 제품과 캐스크 | 용량 · 도수 | 병입 수량 | 규격 출처 |
|---|---|---|---:|---|
| Whiskybase Shop | [글렌카담 2011 아카이브스 #800060](https://shop.whiskybase.com/us/glencadam-2011-arc-archives.html) | 700mL · 57.3% | 151병 | [Whiskybase 273418](https://www.whiskybase.com/whiskies/whisky/273418) |
| Whiskybase Shop | [티니닉 2008 아카이브스 #706271](https://shop.whiskybase.com/us/teaninich-2008-arc-archives.html) | 700mL · 52.4% | 266병 | [Whiskybase 270942](https://www.whiskybase.com/whiskies/whisky/270942) |
| Whiskybase Shop | [링크우드 2007 아카이브스 #805406](https://shop.whiskybase.com/us/linkwood-2007-archives.html) | 700mL · 59.5% | 280병 | [Whiskybase 138551](https://www.whiskybase.com/whiskies/whisky/138551) |
| Whiskybase Shop | [아벨라워 2008 아카이브스 #801193](https://shop.whiskybase.com/us/aberlour-2008-arc-archives.html) | 700mL · 55.5% | 200병 | [Whiskybase 273395](https://www.whiskybase.com/whiskies/whisky/273395) |
| The GlenAllachie | [글렌알라키 2009 마데이라 #7652](https://shop.theglenallachie.com/products/online-exclusive-the-glenallachie-2009-madeira-hogshead-single-cask-7652) | 700mL · 59.5% | 284병 | [Whiskybase 313522](https://www.whiskybase.com/whiskies/whisky/313522) |
| The GlenAllachie | [글렌알라키 2012 아몬틸라도 #6460](https://shop.theglenallachie.com/products/online-exclusive-the-glenallachie-2012-amontillado-hogshead-single-cask-6460) | 700mL · 59.7% | 354병 | [Whiskybase 313526](https://www.whiskybase.com/whiskies/whisky/313526) |
| The GlenAllachie | [메이클 토어 2021 PX #9113](https://shop.theglenallachie.com/products/online-exclusive-4-0-2021-pedro-ximenez-sherry-hogshead-9113) | 700mL · 64.3% | 355병 | [Whiskybase 314345](https://www.whiskybase.com/whiskies/whisky/314345) |
| Whisky-Online Shop | [휘슬피그 10년 라이 #102222](https://www.whisky-online.com/products/whistlepig-rye-whiskey-single-barrel-102222-whisky-online-exclusive) | 750mL · 53.1% | 120병 | 판매처 사양표 |
| Whisky-Online Shop | [휘슬피그 10년 라이 #102130](https://www.whisky-online.com/products/whistlepig-rye-whiskey-single-barrel-102130-whisky-online-exclusive) | 750mL · 52.5% | 120병 | 판매처 사양표 |
| Whisky-Online Shop | [글렌드로낙 1992 셰리 버트 #220](https://www.whisky-online.com/products/glendronach-1992-2018-26-year-old-single-cask-220-whisky-online-exclusive) | 700mL · 54.7% | 457병 | 판매처 사양표 |

- [Whiskybase Shop](https://shop.whiskybase.com/us/service/shipping-rates/)에서 독립병입 브랜드 Archives의 The Fishes of Samoa 시리즈 4종을 조회한다. 현지 세금 포함 표시가이며 국제 운임은 포장 무게에 따라 달라진다.
- [The GlenAllachie](https://shop.theglenallachie.com/pages/shipping-costs-and-information) 공식 숍의 온라인 전용 병입 3종과 [Whisky-Online Shop](https://www.whisky-online.com/pages/delivery-information-international)의 전용 캐스크 3종을 조회한다. 휘슬피그의 수량은 750mL 본품 기준이다.
- **판매처 배송 안내**에서 국가별 조건을 확인한다. 상품별 배송 가능 여부, 실제 운임, 세금과 부대비용을 확인할 때까지 해외 표시가는 총액이나 목표가 판정에 사용하지 않는다. 판매처별 신상품 자동 수집은 지원하지 않는다.

### 키햐와 술담화

**판매처별 제품 보기**에서 키햐 또는 술담화를 고른 뒤 **가격·환율 갱신**을 누른다. 왼쪽은 선택한 판매처의 지원 제품과 규격을 보여준다. 오른쪽에서는 같은 제품과 규격을 파는 다른 매장도 비교한다. 등록 링크는 갱신 전에도 열 수 있다.

| 제품 | 키햐 | 술담화 |
|---|---|---|
| 탐나불린 셰리 캐스크 700mL 40% | [픽업](https://m.kihya.com/goods/goods_view.php?goodsNo=1000014619) | — |
| 글렌피딕 12년 700mL 40% | [픽업](https://m.kihya.com/goods/goods_view.php?goodsNo=1000015010) | — |
| 솔송주 375mL 13% | [국내 택배](https://m.kihya.com/goods/goods_view.php?goodsNo=1000006807) | [국내 택배](https://www.sooldamhwa.com/damhwaMarket/detail/93) |
| 감홍로 360mL 40% | [국내 택배](https://m.kihya.com/goods/goods_view.php?goodsNo=1000018886) | — |
| 감홍로 400mL 40% | — | [국내 택배](https://www.sooldamhwa.com/damhwaMarket/detail/1264) |

- **국내 택배**는 일반 지역 한 병 기준이다. 키햐는 조건부 배송비 구간표와 실제 표시 운임을, 술담화는 페이지의 무료 배송 기준과 구조화된 국내 배송비를 대조한다. 금액이 불일치하면 총액과 알림을 보류한다. 제주·도서산간 등 지역 추가 운임과 별도 쿠폰은 반영하지 않는다. 수입 세금은 적용하지 않는다.
- **키햐 픽업**은 매장 선택 전의 표시가만 보여준다. 방문할 지점의 재고와 수령 조건을 확인한 뒤 **확인한 가격 입력**에서 지점명과 비용을 저장한다. 확인 전에는 최저 총액과 알림에서 제외한다.
- Windows에서 Python이 키햐 인증서 체인을 검증하지 못할 경우 Windows 기본 `curl.exe`로 등록된 키햐 상품만 다시 요청한다. 두 경로 모두 HTTPS 인증서 검증을 사용한다. 연결 실패 시 기존 조회값은 참고용으로 남는다.

[솔송주 375mL 비교 화면](docs/solsongju.png)

### 데일리샷과 해외 판매처

| 고정 규격 | 국내 지점 표시가 갱신 | 해외 표시가·재고 갱신 | 해외 수동 확인 |
|---|---|---|---|
| 탐나불린 셰리 캐스크 700mL 40% | [데일리샷](https://dailyshot.co/m/item/4330) | [Whiskysite.nl](https://www.whiskysite.nl/en/tamnavulin-sherry-cask.html) | [Passion for Whisky](https://www.passionforwhisky.com/en/whisky/scotch-whisky/single-malt-whisky/speyside/tamnavulin-whisky-distillery/41262-tamnavulin-sherry-cask-edition.html) |
| 레드브레스트 루스타우 700mL 46% | [데일리샷](https://dailyshot.co/m/item/28963) | [Whiskysite.nl](https://www.whiskysite.nl/en/redbreast-lustau-070-ltr-46.html) | [The Whisky Shop](https://www.whiskyshop.com/redbreast-lustau) |
| 글렌피딕 12년 700mL 40% | [데일리샷](https://dailyshot.co/m/item/2329?item=303432) | [Whiskysite.nl](https://www.whiskysite.nl/en/glenfiddich-12-years-old.html) · [Whisky International Online](https://whiskyinternationalonline.com/products/glenfiddich-12-year-old-whisky-40) | [Passion for Whisky](https://www.passionforwhisky.com/en/whisky/scotch-whisky/single-malt-whisky/speyside/glenfiddich-whisky-distillery/40543-glenfiddich-12-years-our-original-twelve.html) |

- 데일리샷 상세 페이지에서 제품명·용량·도수·지점 표시가를 대조한다. 전국 최저가와 카드 혜택가는 제외한다. 화면 구조가 바뀌거나 조회에 실패하면 해당 지점의 이전 값은 참고용으로만 남긴다.
- 해외 상품 페이지의 JSON-LD와 본문에서 제품명, 규격, 통화와 금액을 대조하고 재고 상태를 읽는다. 고정한 상품만 조회하며, 접근 제한이나 구조 변경이 있으면 자동 가격을 보류한다. 과거에 직접 확인한 견적은 별도 행으로 유지한다. Passion for Whisky와 The Whisky Shop은 자동 조회 시 HTTP 403을 반환해 수동으로 확인한다.
- [Whiskysite의 EU 외 배송 안내](https://www.whiskysite.nl/en/service/shippinginformation-outside-eu/)에 따르면 한국행 주문에는 네덜란드 VAT가 빠질 수 있다. [Whisky International Online의 한국 배송 안내](https://whiskyinternationalonline.com/pages/korean-customer-support)도 참고한다. 표시가와 실제 청구액이 다를 수 있으므로 원산지 증빙, 배송 가능 여부, 보험료, 최종 결제가는 직접 확인한다. 확인 전의 해외 표시가는 목표가 알림이나 예산 판단에 쓰지 않는다.

### 외화와 원화 표시

**환율만 갱신**은 저장된 상품 가격을 유지하고 환율만 새로 조회한다. [Frankfurter v2](https://api.frankfurter.dev/v2/rates?base=KRW&quotes=JPY,TWD,EUR,USD,GBP)에서 원화 기준 환율의 역수를 구해 JPY·TWD·EUR·USD·GBP 각각 **1단위당 원화**를 기준일, 출처와 함께 표시한다. 일본 엔화는 1엔 기준이다. 누락된 값은 FCC의 Frankfurter v1과 [한국은행 ECOS](https://ecos.bok.or.kr/)로 보완한다. 평일에는 이전 날짜의 환율에 대해 더 최근 한국은행 자료가 있는지도 확인한다.

판매처의 금액에 환율을 곱하고 원 단위로 반올림한다. 실시간 카드 승인 환율과는 차이가 날 수 있다. 직접 입력한 환율을 우선한다. 갱신에 실패한 자동 환율이나 기준일이 7일 넘게 지난 환율은 참고용으로만 남긴다. 상품가와 과세환율은 구분한다.

## 한국 직배송 한 병의 예상 세금

1. 해외 판매처 금액을 펼쳐 **세금 계산 · 견적 입력**을 누른다. 발송국의 세금과 내륙 운임은 상품가에, 명확히 구분되는 국제 운임과 보험료는 배송비에 넣는다. 두 금액은 같은 통화로 적고 확인된 무료 배송만 0을 쓴다.
2. **한국 직배송 · 자가사용 한 병** 또는 **소액 면제 미적용**을 선택한다. 여행자 휴대품, 합산과세, 묶음, 특례 주류는 자동 견적 범위에서 제외한다. 이미 수입 세금이 포함된 견적은 직접 입력을 사용한다.
3. **관세청 환율 불러오기**로 [관세청 해외직구 계산기](https://www.customs.go.kr/kcs/ad/tax/BuyTaxCalculation.do?mi=2853)의 통화별 과세환율을 읽는다. 화면의 날짜는 앱이 값을 조회한 날이다. 실제 수입신고일에 적용되는 값은 [관세청 국가별 환율](https://unipass.customs.go.kr/csp/index.do?tgMenuId=MYC_MNU_00000339)에서 확인해 수정할 수 있다. 다음 날부터는 세액을 다시 확인해야 총액에 반영된다.
4. **예상 세금 계산**을 누르고 내역을 확인한다. 세금 외 수수료와 재고, 수령 가능 여부, 출시판을 확인하고 저장한다. 총액은 선택한 상품 환율로 환산한 상품가와 배송비에 예상 세금과 수수료를 한 번씩 더한 금액이다.

[자가사용 인정기준 별표 11](https://www.law.go.kr/LSW/flDownload.do?flSeq=159235009#page=1)과 [관세청의 산식](https://www.customs.go.kr/kcs/ad/tax/BuyTaxCalculation.do?mi=2853)에 따라 한 병 1L 이하, 물품가격 미화 150달러 이하의 자가사용 소액 요건을 충족한다고 선택하면 관세와 부가세를 0으로 추정한다. 과세가격에는 구분된 국제 운임과 보험료까지 포함한다. 소액 요건을 벗어나면 과세가격 전체에 관세를 적용한다. 위스키와 와인의 관세율을 비우면 [공식 계산기의 기본관세 선택값](https://www.customs.go.kr/js/common/buyTax.js) 30%를 가정한다. 다른 주종의 과세 견적은 관세율 입력이 필요하다. 협정·양허세율은 증빙과 적용 조건을 확인한 뒤 직접 입력한다.

| 카탈로그 분류 | 주세 | 교육세 |
|---|---|---|
| 위스키·진·럼·리큐르·일반 증류주 | 과세가격과 관세 합계의 72% | 주세의 30% |
| 와인 | 같은 합계의 30% | 주세의 10% |
| 약주 | 같은 합계의 30% | 제외 |
| 맥주 8L 미만 | 1L당 885.7원 | 주세의 30% |

[주세법 제8조](https://www.law.go.kr/LSW/lsInfoP.do?lsId=001566)와 [교육세법 제3조·제5조](https://www.law.go.kr/LSW/lsInfoP.do?lsId=001729)를 기준으로 했다. 부가세가 적용되면 과세가격·관세·주세·교육세 합계의 10%를 더한다. 계산 단계마다 원 미만을 버리며 실제 통관 시점의 품목 분류, 세율, 환율과 징수 단위에 따라 고지액이 달라질 수 있다.

[가상 세액 예제](examples/tax-offer.json)는 상품 150달러와 별도 국제 운임 20달러에 과세환율 1,000원을 적용한다. 주세 122,400원과 교육세 36,720원이 나온다. 결제 환율 1,100원과 수수료 700원을 적용한 총액은 346,820원이다. `tax_mode`는 `personal` 또는 `full`, `customs_rate`와 `customs_usd`는 과세환율, `tax_day`는 확인일, `tax_confirmed`는 확인 여부, `duty_pct`는 선택 관세율이다. 세액은 입력값으로 다시 계산한다. 기존 수동 견적은 `tax_mode`를 생략한다.

## 조건 검색과 FreeLLMAPI

**조건 검색 · FreeLLMAPI**에서 주종, 선호·제외 향미, 예산을 직접 고르면 키 없이 검색된다. 선호 향미 중 하나가 일치하면 포함하고, 제외 향미가 하나라도 있으면 제외한다. 한도를 입력하면 선택한 규격의 확인된 최저 총액이 한도를 넘는 제품이 숨겨지고 가격 미확인 제품은 남는다.

자연어 분석을 쓰려면 [FreeLLMAPI](https://github.com/tashfeenahmed/freellmapi)에서 본인 공급자와 통합 키를 설정한다. 앱의 **FreeLLMAPI로 조건 읽기**를 펼쳐 데스크톱 31415 또는 로컬 서버 3001을 선택하고 통합 키를 입력한다. **연결 확인**은 모델 목록만 요청한다. 모델은 기본 `auto` 또는 본인의 모델 ID를 사용한다. [API 문서](https://github.com/tashfeenahmed/freellmapi/blob/main/docs/en/api/OVERVIEW.md)

“15만원 이하 바닐라 위스키, 피트 제외”처럼 입력하고 **문장 분석**을 누른다. 직접 입력한 문장과 공개 분류·향미 목록이 로컬 게이트웨이를 통해 외부 공급자에 전달될 수 있다. 시음 파일과 DB는 보내지 않는다. 앱은 통합 키를 로컬 게이트웨이 인증에만 사용하고 입력 창을 닫으면 키 입력란을 제거한다. 게이트웨이와 공급자의 기록 설정은 별도다. 검토한 뒤 **전체 제품에 적용**을 눌러야 후보와 예산이 바뀐다. 모델은 가격, 재고, 세금과 알림을 정할 수 없다.

## 내 기록과 견적 작성

- Markdown은 `## 2026년 1월 3일 · 제품명` 다음 줄에 시음 본문을 쓴다. TXT는 파일 이름을 제품명으로 사용한다. `제품명_260103_183000.txt`처럼 날짜를 넣을 수 있다. `notes.txt`는 첫 줄을 제품명으로 읽는다. UTF-8, UTF-16 BOM, CP949를 지원한다.
- 견적은 [예제](examples/offers.json)와 같은 UTF-8 JSON 배열로 작성한다. `sample: true`인 가상 자료는 이력과 알림에서 제외한다. 예제는 고정 날짜를 사용하므로 유효기간 이후에는 참고용으로만 표시된다. 실제 견적은 날짜와 출처를 직접 확인한 후 `sample`을 뺀다.
- `catalog_id` 또는 `product_name`으로 제품을 지정한다. [한글·영문 상품명 예제](examples/matched-offers.json)를 가져오면 글렌피딕 12년 한 병에 세 가상 매장의 가격이 붙는다. 등록된 별칭만 인식하며 두 필드가 모두 있으면 같은 제품을 가리켜야 한다. 이름 끝의 `700mL`, `70cL`, `0.7L`, `0,7L`는 `ml`과 대조한다. 등록된 상품 주소가 다른 규격을 가리키면 해당 행만 거절한다.
- [바코드 견적 예제](examples/barcode-offers.json)처럼 `gtin` 문자열과 규격으로 후보가 하나로 좁혀지면 이름과 ID를 생략할 수 있다. 직접 적은 이름·ID·`whiskybase_id`는 모두 일치해야 한다. 바코드가 없는 기존 견적도 그대로 읽는다.
- `edition`, `ml`, `abv_tenths`, `bottles`를 확인한다. 46%는 460이다. 해당 시 `vintage`, `batch`, `cask`를 추가한다. `confirmed`는 규격을 확인한 경우에만 true로 설정한다. 묶음이나 출시판 미상은 보류한다.
- `price`와 `shipping`은 같은 통화, `extras_krw`는 원화 정수다. 부대비용이 이미 포함됐다면 `included`를 true로 설정한다. `available`과 `korea_delivery_or_pickup` 모두 true일 때만 금액을 비교한다. `observed`는 확인일, `checked_at`은 선택 사항인 시간대 포함 ISO 시각이다. `valid_days`는 0~30일이며 기본 7일이다.
- 입력 오류가 있는 행은 번호와 필드명을 표시한다. 유효한 행은 계속 비교한다. 직접 입력한 지점별 견적은 저장하고, 파일 견적은 해당 세션에 반영한다. 유효한 실제 가격 관측 내역과 목표가 도달 기록은 로컬 DB에 남는다.

## 데이터 보관

선택한 메모는 현재 서버 프로세스의 메모리에서만 읽는다. 같은 주소를 연 로컬 탭들은 세션을 공유한다. 갱신 요청은 고정한 상품 주소 37개와 시세 환율에 사용한다. 관세청 환율 조회와 선택형 FreeLLMAPI 요청은 각각의 버튼으로 실행한다. 입력한 판매처 주소는 사용자가 링크를 열 때만 브라우저에서 방문한다.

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

# 국가별 해외 탐색과 환율 갱신. 같은 DB를 지정하면 저장한 상품가를 다시 환산한다.
.\.venv\Scripts\python.exe -X utf8 -m dig_drink_commerce --db .build/market.db --refresh --country 일본
.\.venv\Scripts\python.exe -X utf8 -m dig_drink_commerce --db .build/market.db --fx --country 대만

# 해외 한정판과 독립병입 검색
.\.venv\Scripts\python.exe -X utf8 -m dig_drink_commerce --rare
.\.venv\Scripts\python.exe -X utf8 -m dig_drink_commerce --refresh --rare --seller "Whiskybase Shop"

# 갱신은 등록 상품 전체에 적용하고 결과만 판매처별로 표시한다.
.\.venv\Scripts\python.exe -X utf8 -m dig_drink_commerce --refresh --seller 키햐
.\.venv\Scripts\python.exe -X utf8 -m dig_drink_commerce --refresh --seller 술담화

# 공개 사이트에 연결하지 않는 테스트
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -v
```

터미널 실행은 `--db`를 지정하지 않으면 메모리 DB를 사용한다. [선택적 화면 테스트](tools/check_ui.py)는 Chrome과 Playwright가 필요하다. [설치 스크립트](tools/bootstrap.py)는 원본의 고정 커밋에서 필요한 모듈만 읽어 `ddc-drink-core`와 `ddc-fcc-pricing`을 만들고 이 앱과 함께 설치한다. 원본 작업 폴더의 미커밋 변경 사항은 반영하지 않는다.
