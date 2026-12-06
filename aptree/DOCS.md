# Aptree 관리비 애드온

아파트리(`aptree.co.kr`) 관리비 고지서를 영구 아카이브하고, 최신 고지서 센서 및 신규 고지서 발급 감지 센서를 **MQTT Discovery**로 Home Assistant에 제공하는 애드온입니다.

## 주요 특징

1. **영구 보관 & 중복 조회 방지**
   - 한 번 조회한 월별 고지서는 `/data/cache.json`에 영구 저장됩니다.
   - 애드온 재시작 시 캐시가 이미 있으면 외부 서버에 접속하지 않고 캐시 데이터를 즉시 MQTT로 발행합니다.
   - 주기 확인 시 이미 보관된 최신 월(`latest_month`)에 도달하면 즉시 중단합니다.
2. **사이트 부하 최소화**
   - 월별 조회 간 `request_delay_seconds`(기본 5초) + 0~1.5초 랜덤 지터를 적용합니다.
   - 동기화 완료 즉시 HTTP 세션을 닫아 대기 시간 동안 서버 연결을 유지하지 않습니다.
3. **신규 고지서 알림 자동화 지원**
   - `sensor.aptree_target_month` 상태값이 최신 고지서 연월(예: `202611`)로 갱신될 때 Home Assistant 자동화 트리거로 활용할 수 있습니다.
4. **Ingress 웹 관리 UI**
   - **고지서 조회**: 연도별 12개월 당월부과금 추이(전년 동월 비교) 및 월별 상세 내역(4대 공과금 + 전체 항목 전월 대비 증감)
   - **동기화 · 로그**: 최신 고지서 확인, 지정 연월 가져오기, 지정 연도 전체 순차 수집, 실시간 로그 확인

## 신규 고지서 알림 자동화 예시

```yaml
alias: 관리비 신규 고지서 알림
trigger:
  - platform: state
    entity_id: sensor.aptree_target_month
condition:
  - condition: template
    value_template: >
      {{ trigger.from_state.state not in ['unknown', 'unavailable', 'None', '']
         and trigger.to_state.state not in ['unknown', 'unavailable', 'None', '']
         and trigger.to_state.state > trigger.from_state.state }}
action:
  - service: notify.mobile_app_my_phone
    data:
      title: "관리비 고지서 발급"
      message: >
        {{ state_attr('sensor.aptree_target_month', 'month_label') }} 관리비 고지서가 발급되었습니다.
        (당월부과금: {{ '{:,}'.format(states('sensor.aptree_dangweolbugwageum_fee') | int(0)) }}원)
```
