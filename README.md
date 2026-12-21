# dig_drink_commerce

“바닐라 향과 무화과 향이 좋았다”라는 기록에서 출발해, 아직 마시지 않은 술을 추천하고 국내 구매와 해외 직배송에 드는 한 병 비용을 비교한다.

**v0.1.0 · 로컬 실행 예제**

[개발 계획과 완료 조건](docs/DEVELOPMENT_PLAN.md) · [원본 커밋과 파일 목록](sources.lock.json) · [통합 테스트](tests/test_integration.py)

## 15만 원으로 어떤 한 병을 고를 수 있을까?

아래 표는 **가상 메모와 가상 견적**으로 실행한 결과다. 카탈로그와 추천 알고리즘은 dig_drink에서, 통화 환산 함수는 FCC에서 가져온다. 가격, 규격, 환율, 수령 가능 여부는 모두 예제용이다.

| 추천 제품과 근거 | 판매처 | 한 병 예상 총액 | 100mL당 | 예산 판정 |
|---|---|---:|---:|---|
| 탐나불린 셰리 캐스크 · 바닐라 | 국내 A | 58,000원 | 8,286원 | 이내 |
| 같은 출시판 700mL | 해외 B | 61,100원 | 8,729원 | 이내 |
| 같은 출시판 700mL | 해외 C | 배송비 미확인 | — | 보류 |
| 레드브레스트 루스타우 에디션 · 무화과 | 해외 E | 146,800원 | 20,971원 | 이내 |
| 같은 출시판 700mL | 국내 D | 159,000원 | 22,714원 | 초과 |

해외 E는 상품가 78달러와 배송비 14달러에 예제 환율 1,400원을 곱하고 부대비용 18,000원을 더한다. 예산을 146,799원으로 바꾸면 1원 초과로 판정한다. 비용이 빠진 해외 C는 최저가 후보에서 빠진다.

## 실행하기

Git, Python 3.10 이상, uv 0.12.x를 준비한다. Windows에서 Python 3.10.8과 uv 0.12.13으로 확인했다.

```powershell
git clone https://github.com/mymh121-spec/dig_drink_commerce.git
cd dig_drink_commerce
python.exe -X utf8 tools/bootstrap.py --fetch
.\.venv\Scripts\python.exe -X utf8 -m dig_drink_commerce --budget 150000
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -v
```

macOS와 Linux에서는 첫 설치에 `python3 tools/bootstrap.py --fetch`, 실행에 `.venv/bin/python -m dig_drink_commerce`를 사용한다. 테스트는 `.venv/bin/python -m unittest discover -s tests -v`로 실행한다.

첫 설치에서 원본 커밋이 필요하면 `--fetch`가 공개 저장소에서 해당 커밋을 받아 `.sources/`에 보관한다. 이후에는 `python.exe tools/bootstrap.py`로 오프라인 재설치할 수 있다. **코드나 잠금 파일을 수정하면 설치를 다시 실행한다.** 실행과 테스트는 `.venv`에 설치한 패키지를 사용한다. 이 프로젝트가 만드는 두 의존 패키지는 PyPI에 배포하지 않는다.

## 세 저장소가 나누는 일

| 저장소 | 통합판에서 설치하는 패키지 | v0.1에서 사용하는 기능 |
|---|---|---|
| [dig_drink](https://github.com/mymh121-spec/dig_drink/tree/ec18ea1135229a2d26dcb0de11f9793f609ea9bf) | `ddc-drink-core` | 카탈로그, 시음 기록 해석, 마신 제품 제외, 향미 근거 추출, 단가 표시 |
| [FCC](https://github.com/mymh121-spec/FCC-future-commerce-challenge-261122/tree/36f9dbd4b7a65e87f254d6b5895aa389e4b8f510) | `ddc-fcc-pricing` | 상품가와 배송비 합계의 원화 환산 |
| 이 저장소 | `dig-drink-commerce` | 출시판·용량·도수 구분, 수령·재고·비용 확인, 예산 판정과 표시 |

[설치 스크립트](tools/bootstrap.py)는 원본 두 곳의 고정 커밋에서 허용한 파일만 읽고 임시 빌드 폴더에 Python 패키지로 구성한다. 원본이 독자적으로 배포하는 패키지가 생기면 이 단계를 교체한다. 원본 작업 폴더의 수정 사항, 개인 메모, DB, API 키는 읽지 않는다.

## 지금 확인할 수 있는 범위

- 기본 실행에는 계정이나 LLM 키가 필요 없다. 가상 기록 1건과 판매처 견적 5건을 사용한다.
- 입력 옵션은 한 병 예산 `--budget`이다. 예제는 KRW와 USD를 지원하며, 같은 통화로 표시된 상품가와 배송비를 합산한다.
- 실제 개인 메모 가져오기, 실시간 판매처·환율 조회, 세액 자동 산정, 알림, 화면 개발은 [다음 단계](docs/DEVELOPMENT_PLAN.md)에 있다. 주문과 결제는 실행하지 않는다.
