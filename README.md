# Aptree 관리비 Home Assistant Add-on

아파트리(`aptree.co.kr`) 관리비 고지서를 **영구 보관(아카이브)**하고, Home Assistant에 **MQTT Discovery**로 최신 고지서 및 신규 발급 감지 센서를 제공하는 애드온 저장소입니다.

## 설치 방법

1. Home Assistant → **설정** → **애드온** → **애드온 스토어** → 우측 상단 `⋮` → **저장소**
2. 아래 저장소 URL을 추가합니다:
   ```text
   https://github.com/GalaxyGiant/ha-app-aptree
   ```
3. **Aptree 관리비** 애드온을 설치하고 **구성** 탭에서 아이디, 비밀번호, 단지 코드(기본 `5423`)를 입력한 뒤 시작합니다.
4. 사이드바의 **아파트리 관리비** (Ingress UI)에서 연도별/월별 고지서를 조회하거나 과거 연도 데이터를 순차 수집할 수 있습니다.

## 주요 기능

- **기존 `custom_components/aptree`와 100% 동일한 엔티티 ID** (`sensor.aptree_target_month`, `sensor.aptree_dangweolbugwageum_fee`, `sensor.aptree_jeongi_fee` 등 52개)
- **신규 고지서 발급 감지**: `sensor.aptree_target_month` 상태 변경으로 푸시 알림 자동화 구성 가능
- **영구 아카이브**: `/data/cache.json`에 모든 연·월 고지서 누적 저장 (재시작 시 외부 조회 없음)
- **사이트 부하 방지**: 요청 간 지연(기본 5초 + 랜덤 지터), 조회 완료 후 HTTP 세션 즉시 종료, 미수집 월만 순차 조회
- **Ingress 웹 UI**: 연도별 12개월 추이(전년 동월 대비), 월별 상세(4대 공과금 + 전체 항목 전월 대비), 지정 연월/지정 연도 전체 가져오기, 실시간 로그 뷰어
