# Changelog

## 1.0.1

- 모든 숫자형 관리비·공과금 MQTT 센서에 `state_class: measurement` 추가 (기존 통합구성요소에서 전환 시 발생하는 48개 `state_class_removed` 해결 항목 자동 해소 및 장기 통계 유지)

## 1.0.0

- 최초 릴리즈
- Aptree 월별 관리비 고지서 영구 아카이브(`/data/cache.json`) 및 중복 조회 방지
- 최신 고지서 발급 감지(`sensor.aptree_target_month`) 및 기존 `custom_components/aptree`와 100% 호환되는 MQTT Discovery 엔티티 발행
- 사이트 부하 방지 설계: 요청 간 지연(기본 5초 + 0~1.5초 랜덤 지터), 완료 후 즉시 HTTP 세션 종료, 재시작 시 자동 외부 조회 생략
- Ingress 웹 관리 UI: 연도별 12개월 추이(전년 동월 대비), 월별 상세(4대 공과금 + 전체 항목 전월 대비), 지정 연월/지정 연도 일괄 수집, 실시간 로그 뷰어
