# Aptree 관리비 애드온

> ⚠️ **비공식 통합 고지**
> 이 프로젝트는 **비공식 통합**입니다. 비공개 클라우드 프로토콜 및 웹 페이지 구조는 서비스 제공사의 사정에 따라 예고 없이 변경될 수 있습니다.

> 💡 **서버 부하 주의 및 권장 조회 주기**
> 아파트리(`aptree.co.kr`) 고지서 페이지는 로딩 시간이 필요한 서비스입니다. 해당 클라우드 서비스 서버에 부하를 주지 않도록 주의해 주시기 바라며, 자동 조회 주기는 **12시간 간격(`720`분) 이상을 권장**합니다. 애드온은 동기화가 끝나는 즉시 외부 서버와의 HTTP 세션을 완전히 종료합니다.

---

## 개발 취지 및 동작 방식

아파트 관리비 고지서는 매달 1회 발급되면 내용이 바뀌지 않는 확정 기록입니다. 실시간 조회가 필요하지 않으며, 한 번 발급된 고지서를 매번 다시 조회할 이유도 없습니다.

이 애드온은 **1회 조회한 월별 고지서를 애드온 내부(`/data/cache.json`)에 영구 저장하여 매년·매월 관리비 기록을 직접 보관·관리**하고, 신규 고지서 발급 시 Home Assistant에 알림을 보낼 수 있도록 제작되었습니다.

## 주요 특징

1. **1회 조회 후 영구 저장 & 중복 조회 차단**
   - 한 번 조회한 월별 고지서는 `/data/cache.json`에 영구 저장됩니다.
   - 애드온 재시작 시 캐시가 이미 있으면 외부 서버에 접속하지 않고 보관된 데이터를 즉시 MQTT로 발행합니다.
   - 주기 확인 시 이미 보관된 최신 월(`latest_month`)에 도달하면 즉시 중단하여 불필요한 중복 조회를 막습니다.
2. **사이트 부하 최소화 & 즉시 연결 종료**
   - 월별 조회 간 `request_delay_seconds`(기본 5초) + 0~1.5초 랜덤 지터를 적용해 순차 조회합니다.
   - 동기화 완료 즉시 HTTP 세션을 닫아 대기 시간 동안 서버 연결을 유지하지 않습니다.
3. **신규 고지서 발급 감지 및 알림 자동화**
   - `sensor.aptree_target_month` 상태값이 새로운 최신 연월(예: `202611`)로 갱신될 때 Home Assistant 푸시/디스코드 알림 자동화 트리거로 활용할 수 있습니다.
4. **Ingress 웹 관리 UI**
   - **고지서 조회**: 연도별 12개월 당월부과금 추이(전년 동월 비교) 및 월별 상세 내역(4대 공과금 + 전체 항목 전월 대비 증감)
   - **동기화 · 로그**: 최신 고지서 확인, 지정 연월 가져오기, 지정 연도 전체 순차 수집(미수집 월만), 실시간 로그 확인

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
