# 작업 진행 상황 (대시보드 개편)

담당: D 신효섭 · 브랜치 `feat/dashboard-redesign` (main `7502ea4`에서) · 표시: ✅ 완료 · 🤖 실기기 필요 · 🗣️ 팀 합의 필요

## 단계

| 단계 | 내용 | 상태 | 결과물 |
|---|---|---|---|
| 1 | 기존 대시보드 분석·문제 도출 | ✅ 12-01 | [DASHBOARD_ANALYSIS.md](DASHBOARD_ANALYSIS.md) |
| 2 | 실제 서비스 레퍼런스 조사 (30개 확인, 14개 제외) | ✅ 12-01 | [REFERENCE_RESEARCH.md](REFERENCE_RESEARCH.md) |
| 3 | 레퍼런스별 비교 | ✅ 12-01 | 같은 문서 비교표·종합 |
| 4 | 개선 방향·화면 구조 설계 | ✅ 12-01~02 | [DASHBOARD_REDESIGN_PLAN.md](DASHBOARD_REDESIGN_PLAN.md) |
| 5 | 세부 계획·우선순위 | ✅ | 같은 문서 6절 |
| 6 | 화면·판단 함수 수정 | ✅ 12-02 | `static/index.html`, `js/model.js`, `report.html`, `settings.html`, `css/subpage.css` |
| 7 | 기능별 테스트·디버깅 | ✅ Mock / 🤖 실기기 남음 | [TEST_REPORT.md](TEST_REPORT.md) |
| 8 | 결과 검토·추가 개선 | ✅ (D 피드백 6회 반영) | 아래 기록 |
| 9 | 변경 사항·팀원 전달 사항 | ✅ | [CHANGELOG.md](CHANGELOG.md), [INTEGRATION_GUIDE.md](INTEGRATION_GUIDE.md) |

## 진행 기록

- **12-01** 분석, 레퍼런스 조사. 1차 개편: 로봇 상태를 맨 위로, 실시간 어휘(연결·지연·끊김·작동·대기·오류·수신), 명령 기록(보고 후에만 완료), 기능 구현 단계, 시연 데이터 보라색 구분, 설명 접기. 모델 함수·테스트 추가.
- **12-02** D 피드백 반영
  1. "너무 심플" → 관제센터형 테마, 원형 게이지, 오늘 타임라인, 7일 막대
  2. 디자인 이미지 2장(로봇 관제 대시보드, Wizecare) 기준으로 다시 구성
  3. "MechDog 그림 필요 없음, 굳이? 싶은 것 지우기" → 그림·중복 카드·레일·무대·중복 타일 제거
  4. "복약 알림이 너무 큼, 칸 맞추기" → 도넛 CSS 복구, 2열 일정, 카드 높이 맞춤·순서 조정
  5. "로봇 상태·알람은 메인, 돌봄·재활 기능은 다른 페이지" → 관제 센터 / 돌봄·재활 기능 두 화면
  6. "리포트·설정은 왜 색이 달라?" → 같은 테마·메뉴 적용 (인쇄는 흰 종이)
- 문서 7개 작성, 커밋 (push는 D 확인 후).

## 남은 일 (금·토 통합 테스트 전후)

| 우선 | 일 | 담당 |
|---|---|---|
| 🤖 1 | Supabase 모드 + Pi·MechDog 연결 상태로 [INTEGRATION_GUIDE.md](INTEGRATION_GUIDE.md) 3절 체크리스트 | 전원 (D 진행) |
| 🤖 2 | 결과에 맞게 `model.js FEATURES` 구현 단계 고치기 | D |
| 🗣️ 3 | F4 안내 MP3 파일·번호, 센서 상태 필드 (고정 박자·명령 통로·터치 규칙은 12-03 해결: D-023, robot_commands) | B·C·D · A·B·C·D |
| 4 | 발표 시연 순서에 맞춰 시연 대본 고치기 (화면 구성이 바뀜) | D |
| 5 | 휴대폰 실제 기기에서 한 번 보기 (Safari·Android) | D |
