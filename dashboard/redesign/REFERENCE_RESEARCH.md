# 레퍼런스 조사 및 비교

작성: D 신효섭 (조사 보조: Claude 웹 조사, 2026-12-01) · 쓰임: [DASHBOARD_REDESIGN_PLAN.md](DASHBOARD_REDESIGN_PLAN.md)의 설계 근거

## 요약

- 7개 분야(파킨슨 관리, 노인 돌봄, 임상 모니터링, 재활, 로봇 관제, IoT 대시보드, 낙상·응급 알림)에서 **실제로 페이지·문서를 열어 읽은 30개**를 비교했다.
  열지 못했거나(403·429·인증서 오류 등) 화면 설명이 없던 **14개는 본문에서 뺐다** (부록 A). 조사한 것처럼 쓰지 않았다.
- 의료·돌봄 제품 홈페이지는 대시보드 화면을 글로 설명하지 않는 경우가 많아, 구체적인 규칙은 주로 기술 문서(Grafana, Home Assistant, Datadog, InOrbit, Foxglove, AWS IoT)와 Philips 매뉴얼, Apple 지원 문서, PKG 논문에서 나왔다.
- "시연 데이터와 실제 데이터 구분"을 직접 다룬 레퍼런스는 찾지 못했다 → 해당 규칙은 **(추정)** 으로 표시했다.

## 사용자가 직접 고른 디자인 레퍼런스 (2026-12-02)

조사와 별도로, 화면 모양은 D가 고른 두 이미지를 따랐다 (이미지 파일은 저작권 때문에 레포에 넣지 않음).

| 레퍼런스 | 가져온 것 | PD-Dog에 맞게 바꾼 것 |
|---|---|---|
| 로봇 관제 대시보드 디자인 (Dribbble, "AI Smart Robotic Management Realtime Dashboard", Rakibul Ism for Panze) | 짙은 남색 바탕 위 밝은 유리 프레임, 연한 회청색 패널, 세로 배터리 통, 큰 원형 요약 고리, 탭 메뉴 | 로봇 사진·3D 무대·지도는 쓰지 않음 (우리 데이터가 아님). 큰 고리는 "환자 안전 요약"(위급·주의·확인됨)으로 |
| Wizecare 재활 플랫폼 화면 | 도넛 그래프 + 범례, 세션 막대에 "No data" 표시, 관절 점 자세 | 복약 도넛(1/4), 7일 막대에서 기록 없는 날은 점선 빈칸, 자세 보기는 관절 점만 |

## 실제로 반영한 규칙 (아래 3·4절 중에서)

| 규칙 | 근거 | 반영한 곳 |
|---|---|---|
| 맨 위는 "지금 괜찮은가" (사람 → 돌봄 → 기기 순서) | R22 Grafana, R5 ElliQ, R10 Philips | 관제 센터 1단: 로봇 상태 · 환자 안전 · 오늘 돌봄 |
| 끊김 / 지연 / 신호 없음 / 확인 불가 / 데이터 없음을 다른 말로 | R20 Home Assistant, R22 Grafana, R23 Datadog, R18 Foxglove | `model.js linkView·activityView·sensorRows` |
| 오래된 값은 흐리게 + "n초 전 값", 기록 없으면 0이 아니라 "기록 없음" | R18, R23 | 응답 지연 중 흐리게, 7일 막대 점선 빈칸 |
| 로봇이 끊기면 "감지할 수 없음"을 알린다 | R10 Philips INOP | "◌ 지켜볼 수 없음" |
| 색만으로 구분하지 않는다 (기호 + 단어 + 색) | R10 | ● ◐ ◌ ○ ✓ ✕ ◆ + 단어 |
| 명령은 요청과 로봇 보고를 나눠 표시 (낙관적 표시 금지) | R24 AWS IoT Shadow, R18, R17 InOrbit | 명령 기록: 보내는 중 → 로봇 보고 대기 → 작업 완료 / 오류 발생 / 로봇 보고 없음 |
| 복약은 "안 먹음"이라 단정하지 않는다 | R27 Apple, R2 PKG | "미확인", "기록 없음" (기존 규칙 유지) |
| 시연 데이터는 항상 보이는 배지 + 띠 (추정) | R18 확장 | "◆ 시연 데이터" 칩·띠, 카드 배지 |
| 설명은 접어 두고 한 줄만 | R10, 멘토 피드백 | 카드마다 "ⓘ 어떻게 동작하나요?" |

반영하지 않은 것: 낙상 알림 단계 진행 표시줄(로봇 음성 확인 단계가 아직 없음), 기기 이상 전용 색(DB `severity`가 위급·주의 두 단계뿐이라 팀 합의 필요), 18px 본문(카드 밀도 때문에 15~16px 유지).

---

# 원본 조사 보고서 (2026-12-01)

### 0. 읽기 전에: 정직성 메모

1. **확인 방법 표기**
   - `페이지 확인`: WebFetch로 본문을 실제로 읽음
   - `문서 확인`: 공식 문서나 매뉴얼 페이지를 읽음
   - `논문 확인`: 학술 논문 본문을 읽음
   - `검색 요약만 확인`: 검색 결과 요약만 봄. 원문은 열지 못함
2. **추정 표기**: 내 추론은 모두 **(추정)** 으로 표시했다.
3. **마케팅 페이지의 한계**: 대부분의 의료·돌봄 제품 사이트는 대시보드 화면을 글로 설명하지 않는다. 스크린샷은 있어도 alt text가 "Man looking at tablet" 수준이다. 그래서 "레이아웃"이나 "시각화" 항목에 **"페이지에 서술 없음"** 이 많다. 서술이 없는 스크린샷은 묘사하지 않았다.
4. **구체적 규칙의 출처**: 상태 어휘, 알림 등급, 명령 확인처럼 구체적인 설계 규칙은 주로 다음 출처에서 얻었다.
   - 기술 문서: Grafana, Datadog, Home Assistant, ThingsBoard, AWS IoT, InOrbit, Foxglove
   - 의료기기 매뉴얼: Philips
   - Apple 지원 문서
   - 논문: PKG
5. **실패·제외 목록**은 문서 끝 부록에 있다.

---

### 1. 레퍼런스 상세

#### 분야 1. 파킨슨병 관리 앱/서비스

##### R1. StrivePD (Rune Labs)

- **분야**: 파킨슨병 증상·복약 추적. Apple Watch 기반이며 FDA 510(k)를 받았다.
- **확인한 URL**
  - https://www.runelabs.io/ (페이지 확인)
  - https://www.strive.group/ (페이지 확인)
  - https://apps.apple.com/us/app/strivepd/id1275051699 (앱스토어 설명 확인)
  - 처음 시도한 https://www.runelabs.io/strivepd 는 404였다.
- **확인 방법**: 페이지 확인 + 앱스토어 설명 확인
- **전체 레이아웃과 디자인**
  - 페이지에 레이아웃 서술은 없다.
  - 스크린샷 alt text는 "Strive mobile app and Strive watch app" 같은 수준이라 화면 내용을 묘사할 수 없다.
- **핵심 정보 배치**
  - 임상의용 포털은 "curated dashboards summarizing a range of patient data sources"라고 소개된다.
  - 임상의에게 보이는 데이터 범주:
    - "Daily pattern of Tremor and Dyskinesia (FDA-cleared)"
    - "Sleep patterns, mobility metrics, fall risks"
    - "Symptoms and side effects", "Medication adherence"
  - 앱 3.7.0에는 진료 준비용 **"My Day" 카드**가 있다.
- **그래프·시각화**
  - 앱스토어 설명: 증상, 복약, 활동, 메모를 "charts and trends"로 합쳐서 보여준다.
  - 워치가 감지한 떨림(tremor)과 이상운동(dyskinesia)을 시각화한다.
  - 증상 추세를 복약·활동과 **나란히(alongside)** 보여준다.
  - 차트 형태는 서술되지 않았다.
- **실시간 상태 표시**: 서술 없음.
- **알림·경고**
  - 3.4.0 업데이트: "full-screen alarms can sound through silent mode"
  - 복약 알람에서 snooze / log / dismiss 중 하나를 고를 수 있다.
- **사용자 편의성**
  - "free, easy-to-use care companion tool"이라고 소개한다.
  - 워치에서 원탭으로 증상을 기록한다(3.3.0).
  - 워치를 차지 않은 밤에는 수면을 수동으로 입력한다. 데이터 공백을 사용자가 메울 수 있다는 뜻이다.
- **우리 대시보드에 적용할 점**
  - 주간 리포트에 **복약 시점 마커와 훈련 결과를 한 시간축에 나란히** 놓는다. 예: 보행 훈련의 케이던스 위에 복약 시각을 세로선으로 표시.
  - 복약 알림은 "미확인"이 되면 대시보드에서 **스누즈·확인 상태를 그대로 보여준다**. 로봇 쪽 머리 터치가 앱의 "log"에 해당한다.
  - 데이터가 없는 날(로봇 꺼짐)은 빈칸 대신 "기록 없음"으로 명시한다. StrivePD가 수면 수동 입력을 둔 것과 같은 이유다.

##### R2. PKG (Personal KinetiGraph, Global Kinetics)

- **분야**: 파킨슨 운동증상 객관 측정. 손목 로거를 착용한다.
- **확인한 URL**
  - https://pmc.ncbi.nlm.nih.gov/articles/PMC7193385/ (논문 확인)
  - 제조사 도메인 https://www.globalkineticscorporation.com/ 은 **도메인 정지 페이지**였다. 제조사 자료는 확인하지 못했다.
- **확인 방법**: 논문 확인. 보조로 검색 요약을 함께 봄.
- **전체 레이아웃**: 논문은 그래프 레이아웃을 자세히 서술하지 않는다. 목표 범위 음영에 대한 언급도 없다.
- **핵심 정보 배치**
  - 요약 점수 4개가 핵심이다.
    - 서동 점수 중앙값(median BKS)
    - 이상운동 점수 중앙값(median DKS)
    - 떨림 시간 비율(PTT)
    - 부동 시간 비율(PTI)
  - "reminder compliance"(복약 알림 준수율)도 따로 산출한다.
  - "times when the device was not worn"(미착용 시간)도 따로 산출한다.
- **그래프·시각화**: BKS와 DKS를 2분마다 산출해 보통 6일간 그린다.
- **목표값**
  - "BKS < 25"이면 적절히 치료된 것으로 본다.
  - "DKS < 9"이면 조절된 것으로 본다.
  - PTI는 10%, PTT는 1%를 기준선으로 쓴다.
- **실시간 상태**: 해당 없음(사후 리포트). 다만 **미착용 시간을 별도 지표로** 다룬다.
- **알림·경고(복약)**
  - "The logger can be programmed to remind subjects to take their PD medications by delivering a vibration."
  - "Consumption of medications is acknowledged by the PwP through swiping the logger's smart screen."
  - 즉 진동 알림 → 환자가 화면을 쓸어 넘겨 확인하는 구조다.
- **사용자 편의성**: 환자가 하는 일은 착용과 스와이프뿐이다.
- **우리 대시보드에 적용할 점**
  - **우리 구조와 거의 같다.** "알림 → 머리 터치로 확인"은 PKG의 "진동 → 스와이프 확인"과 대응한다. 그래서 지표 이름을 **"복약 알림 응답률"** 로 정하고, PKG처럼 별도 수치로 보여준다.
  - 다음 셋을 반드시 분리한다.
    - "로봇이 꺼져 있던 시간": PKG의 미착용 시간에 해당
    - "알림을 보냈지만 응답이 없던 시간"
    - "응답함"
  - 훈련 지표(보행 케이던스, 발성 dB)는 **목표선 또는 목표 범위와 함께** 그린다. PKG처럼 "목표 안/밖"을 한눈에 보이게 하는 것이다.

##### R3. Kinesia 360 (Great Lakes NeuroTechnologies)

- **분야**: 파킨슨 원격 연속 모니터링. 손목과 발목에 센서를 단다.
- **확인한 URL**: https://www.glneurotech.com/kinesia-360/ (페이지 확인)
- **전체 레이아웃**: 페이지에 차트 유형과 리포트 레이아웃 서술이 없다.
- **핵심 정보**
  - 측정 항목: tremor, slowness, dyskinesia, mobility, steps, body position
  - 2분마다 중증도 점수를 낸다.
  - 리포트는 "symptom data every two minutes and daily summaries"로 구성된다.
- **그래프·시각화**: 서술 없음.
- **실시간 상태**
  - 임상의가 "view real-time patient compliance"를 할 수 있다.
  - 센서는 "record all day and recharge overnight"이다.
- **알림·경고**: 서술 없음. 페이지에 리마인더 언급도 없다.
- **사용자 편의성**
  - 미리 설정된 스마트폰 앱이 "guides patients through daily use".
  - 20개 이상 언어를 지원한다.
  - 원격 기기 관리로 소프트웨어를 자동 업데이트한다.
- **우리 대시보드에 적용할 점**
  - **"준수(compliance)"를 실시간 1급 지표로 둔다.** 예: "오늘 훈련 1/2회, 복약 2/3회 확인".
  - 매일 요약과 상세 기록을 두 층으로 나눈다. 기본 화면은 일일 요약, 클릭하면 세션 상세.

##### R4. Strolll

- **분야**: 신경질환 AR 재활. 보행 큐잉(gait cueing)을 한다.
- **확인한 URL**: https://www.strolll.co/ (페이지 확인)
- **확인 방법**: 페이지 확인. 내용이 얇음.
- **레이아웃·시각화·상태·알림**: 페이지에 서술 없음.
  - 파킨슨, 시각 라인, 메트로놈 같은 단어도 페이지에 없다.
- **핵심 정보**
  - "Provide consistent gait cueing without setting up floor markers or manually cueing every step"
  - 치료사는 "Create programs, put on the glasses, and start"
  - 세션 중에 난이도와 목표를 조정할 수 있다.
  - 홈 프로그램은 "engagement and progress over time"을 추적한다.
- **사용자 편의성**: 설정 3단계를 한 줄로 설명한다.
- **우리 대시보드에 적용할 점**
  - 우리 레이저 라인 큐잉은 Strolll의 "바닥 마커 없이 일관된 큐잉"과 같은 가치를 준다. 평가자용 한 줄 설명에 이 표현을 차용한다. 예: "바닥 테이프 없이, 로봇이 레이저로 걸음 위치를 표시".
  - 훈련 카드에는 **참여(engagement)와 진행(progress)** 두 축만 우선 보여준다.

---

#### 분야 2. 노인 돌봄 / Aging-in-place 모니터링

##### R5. ElliQ (Intuition Robotics)

- **분야**: 노인용 동반 로봇과 보호자 앱. **우리와 가장 가까운 "로봇 + 보호자 앱" 구조**다.
- **확인한 URL**
  - https://elliq.com/ (페이지 확인)
  - https://elliq.com/pages/caregivers (페이지 확인)
- **전체 레이아웃**: 보호자 앱 화면 목업 6개가 있으나 설명 텍스트가 없어 묘사할 수 없다.
- **핵심 정보(보호자가 보는 것)**
  - "when the loved one was last active"(마지막 활동 시각)
  - 통증이나 기분 변화를 보고하면 오는 알림
  - 수면 불량·몸 상태 이상 알림. 이 내용은 The Verge 리뷰를 인용한 것이다.
  - 복약·수분 섭취 리마인더 설정
  - 일일 운동·웰니스 목표 설정
  - 즉시 영상통화, 사진 보내기
- **그래프·시각화**: 서술 없음.
- **실시간 상태**: 보호자에게 **"마지막 활동 시각"** 을 보여준다는 점만 확인했다.
- **알림·경고**: 알림이 온다는 사실만 확인했다. 등급과 색은 서술이 없다.
  - 페이지는 리마인더 완료 여부가 보이는지도 밝히지 않는다.
- **사용자 편의성**
  - 기기는 사전 설정된 상태로 도착하고, 전원과 Wi-Fi만 있으면 된다.
  - 카메라나 센서보다 덜 침해적이라는 리뷰를 인용한다.
- **우리 대시보드에 적용할 점**
  - 보호자 화면의 첫 줄은 기기 상태가 아니라 **사람 상태**여야 한다. 예: "어머니: 마지막 활동 3분 전".
  - 보호자가 할 수 있는 행동(복약 시간 설정, 훈련 목표 설정)은 **설정 영역으로 분리**한다. 메인 화면은 보기 전용으로 단순하게 둔다.

##### R6. Nobi

- **분야**: 요양시설 천장형 조명 기반 낙상 감지
- **확인한 URL**: https://www.nobi.life/ (페이지 확인)
- **전체 레이아웃**: 서술 없음.
- **핵심 정보(Insights 기능)**
  - 야간 리포트: 취침 시각, 침대에 있던 시간, 매 이탈
  - "Falls and call logs showing who responded and how quickly"
  - 교대·병동·커뮤니티별 돌봄 활동
- **그래프·시각화**: 서술 없음.
- **실시간 상태**: 서술 없음.
- **알림·경고**
  - 고위험 입소자의 경우 "the care team gets a message on their phones"
  - 가족이 아니라 **직원에게** 알림이 간다.
  - 낙상 후 도움까지 평균 4분 미만이라는 KPI를 공개한다.
- **사용자 편의성**
  - "Supported, not watched", "No camera box on the wall"
  - 직원이 조명을 통해 음성으로 대화한다.
  - 페이지에 "Are you OK?" 자동 음성 확인 언급은 없다.
- **우리 대시보드에 적용할 점**
  - 낙상 알림 기록에 **"누가, 언제 확인했고 몇 분 걸렸는지"** 를 남긴다. 예: "낙상 감지 14:02 → 보호자 확인 14:05 (3분)".
  - 평가자에게는 "감지→확인 시간"이 가장 직관적인 성과 지표다.

##### R7. Vayyar Care

- **분야**: 레이더 기반 비접촉 낙상 감지(시설용)
- **확인한 URL**: https://vayyar.com/care/ (페이지 확인)
- **확인 방법**: 페이지 확인. 내용이 얇음.
- **레이아웃·시각화·상태**: 대시보드, 에스컬레이션, 표시 방식 모두 페이지에 서술 없음. 데모 신청만 유도한다.
- **핵심 정보**
  - "Real-time Alerts": 낙상 시 즉시 직원에게 알림
  - 비정상 움직임 패턴 플래그
  - "AI insights"
- **알림·경고**: "automated alerts"만 확인했다.
- **사용자 편의성**: 카메라·웨어러블 대비 비교표가 있다. ✘/✔ 아이콘으로 프라이버시 우위를 표시한다.
- **우리 대시보드에 적용할 점**
  - 평가자용 소개 영역에 **✔/✘ 비교 표기**를 쓰면 글을 줄일 수 있다. 예: "웨어러블 필요 ✘ / 카메라 영상 저장 ✘(관절 좌표만)".
  - 우리 카메라는 영상이 아니라 **관절 좌표(키포인트)만 쓴다**는 점을 아이콘 한 줄로 표시한다. 이 부분은 우리 시스템 사실에 기반한 권장이다.

##### R8. CarePredict

- **분야**: 시설용 웨어러블 활동 패턴 분석
- **확인한 URL**: https://www.carepredict.com/ (페이지 확인)
- **확인 방법**: 페이지 확인. 내용이 얇음.
- **레이아웃·시각화·대시보드**: 페이지에 서술 없음.
- **핵심 정보**
  - "wearable-based alerts, two-way voice, fall detection, and geo-fencing"
  - "AI-driven insights that detect subtle behavior changes"
  - Care Plan Optimization: "Know exactly what care has been provided, by whom, and when"
- **실시간 상태·알림 표시**: "real-time care visibility"라는 말만 있다.
- **우리 대시보드에 적용할 점**
  - 활동 로그의 각 항목을 **"무엇을, 누가(로봇/보호자/환자), 언제"** 3요소로 통일한다.

##### R9. Sensara

- **분야**: 네덜란드 재택 생활패턴 모니터링
- **확인한 URL**: https://sensara.eu/ (페이지 확인, 네덜란드어)
- **확인 방법**: 페이지 확인. 내용이 얇음.
- **레이아웃·알림 유형·대시보드**: 서술 없음.
- **핵심 정보**
  - "leefpatroonmonitoring"(생활패턴 모니터링)
  - "monitoring, alarmering en leefpatrooninzichten"
  - "Rust en vertrouwen door inzicht en vroegsignalering"(인사이트와 조기 신호로 얻는 안심)
- **사용자 편의성**: "Toegankelijke en gebruiksvriendelijke apps"를 내세운다.
- **우리 대시보드에 적용할 점**
  - 보호자용 메시지 톤을 "경보" 위주가 아니라 **"안심 + 조기 신호"** 로 둔다.
  - 정상일 때도 "오늘 이상 없음"을 보여줘야 한다. 이 부분은 (추정)이다.

---

#### 분야 3. 임상 환자 모니터링

##### R10. Philips 환자 모니터 (V24CT 매뉴얼 / IntelliVue 계열)

- **분야**: 병상 환자 모니터 알람 체계
- **확인한 URL**: https://www.manualsdir.com/manuals/183203/philips-v24ct.html?page=164 (매뉴얼 페이지 확인)
- **실패**
  - https://manualmachine.com/philips/mp4050intellivue/7455721-user-manual 는 403이었다.
  - IntelliVue MP40/50의 "INOP = light blue" 색상 정보는 **검색 요약만 확인**했다.
- **확인 방법**: 문서 확인. 색상 일부는 검색 요약만 확인.
- **전체 레이아웃(알람 영역)**: **알람 종류마다 화면 위치를 고정**한다.
  - 빨강 알람: "top right corner"
  - 노랑 알람: "top center"
  - INOP(기술적 이상): "top left corner"
- **핵심 정보 배치**: 생리적 알람(빨강/노랑)과 장비 기술 알람(INOP)을 **구역으로 분리**한다.
- **알림·경고 등급**
  - 빨강은 별표 3개: "***ASYSTOLE"
  - 노랑은 별표 2개: "**HR 56<60"
  - INOP는 두 종류로 나뉜다.
    - 장비 관련 INOP: 설정·하드웨어 결함. 톤이 울린다.
    - 환자 관련 INOP: 신호 처리 문제. "You will not hear an INOP tone with this level of INOP."
  - 심각한 INOP: "System alarms cannot be suspended until the cause of the severe INOP has been eliminated."
  - (검색 요약만 확인) MP20~50 매뉴얼은 알람을 red / yellow / INOP 세 단계로 나눈다. INOP는 "모니터가 알람 조건을 신뢰성 있게 측정·감지할 수 없음"을 뜻한다.
- **실시간 상태**: INOP 자체가 "측정 불가 = 데이터 신뢰 불가" 상태 표시다.
- **사용자 편의성**: **색 + 기호(별표 개수) + 위치**의 3중 부호화로, 색각 이상이 있어도 등급을 구분할 수 있다.
- **우리 대시보드에 적용할 점(핵심 레퍼런스)**
  - "환자 알림(낙상/SOS/약)"과 "로봇 기술 문제(연결 끊김/배터리/센서 오류)"를 **다른 색, 다른 위치**로 분리한다. 로봇 끊김은 INOP에 해당한다.
  - 로봇이 끊기면 **"지금은 낙상을 감지할 수 없음"** 을 명시한다. INOP가 "알람을 감지할 수 없음"을 뜻하는 것과 같다. 끊김은 단순 기기 문제가 아니라 **돌봄 공백**이다.
  - 등급마다 기호를 붙인다. 예: 긴급 `!!!`, 주의 `!!`, 정보 `i`.

##### R11. Masimo Patient SafetyNet

- **분야**: 중앙 모니터링 + 임상의 알림 + 에스컬레이션
- **확인한 URL**
  - https://www.masimo.co.uk/safetynet (페이지 확인)
  - https://www.masimo.com/hospital-automation/uniview/ 는 403이었다.
  - 특허와 2011년 자료는 **검색 요약만 확인**했다.
- **확인 방법**: 페이지 확인. 에스컬레이션 세부는 검색 요약만 확인.
- **전체 레이아웃**
  - 중앙 스테이션 하나에서 최대 500명을 감시한다.
  - 화면은 설정 가능하며, **동시에 최대 40명의 상태**를 보여준다.
  - 화면에서 알람 조사와 추세 데이터 검토를 한다.
- **핵심 정보**: 개요(다수 환자 상태)에서 시작해 알람 조사, 추세 검토로 드릴다운한다.
- **그래프**: "trend data"라는 말만 있다. 형태는 서술 없음.
- **알림·에스컬레이션**
  - 담당 임상의의 Replica 모바일 앱으로 알림이 간다.
  - "automated alarm escalation can help clinicians avoid potentially adverse patient events"
  - (검색 요약만 확인) 1차 담당자가 응답하지 않으면 추가 임상의에게 전달한다.
  - (검색 요약만 확인) 특허에는 알림을 "received, viewed, or declined"로 추적해 에스컬레이션을 가속하는 방법이 서술되어 있다. 특허이므로 실제 제품과 다를 수 있다.
- **사용자 편의성**: 알람은 침상 기기에서 설정하고, SafetyNet은 그 정보를 "병실 밖으로" 전달한다.
- **우리 대시보드에 적용할 점**
  - 알림 상태를 **"전송됨 → 확인됨(보호자 이름·시각) → 해결됨"** 으로 추적한다.
  - 확인 없이 N분이 지나면 "2차 보호자에게 재알림" 같은 에스컬레이션 단계를 타임라인에 보여준다.
  - 데모에서는 "확인" 버튼을 누르면 상태가 바뀌는 흐름 자체가 평가 포인트가 된다.

##### R12. Current Health (Best Buy Health)

- **분야**: 재택 원격 환자 모니터링(RPM)
- **확인한 URL**
  - https://www.currenthealth.com/ (페이지 확인)
  - https://currenthealth.com/insights/blog/advanced-therapy-program-quality-dashboards/ (페이지 확인)
- **전체 레이아웃**: "Dashboard View" 캡션 이미지 1개가 있으나 서술이 없다.
- **핵심 정보(프로그램 대시보드 지표)**
  - 독성 발현 시점
  - "how quickly teams move from onset to treatment"
  - 30일 재입원, 응급실 방문
  - 센서스 추세
  - "Alarm volume and type"
- **그래프**: 형태는 서술 없음. "tracked over time"이라는 말만 있다.
- **실시간 상태**: "refresh with live data"
- **알림·에스컬레이션**
  - 간호사가 트리아지하고 "escalate per your protocol, day or night"
  - 80% 이상을 에스컬레이션 없이 해결한다.
- **사용자 편의성**: 환자는 홈 키트와 앱으로 체온·혈압·산소포화도·증상 체크인을 보낸다.
- **우리 대시보드에 적용할 점**
  - 주간 리포트에 **"알림 건수·종류"와 "발생→대응 시간"** 을 넣는다. 평가자에게 시스템이 "작동했다"는 증거가 된다.
  - 알림 품질(오경보 비율)도 지표로 둘 수 있다. 이 부분은 (추정)이다.

##### R13. Health Recovery Solutions (HRS)

- **분야**: RPM, 환자용 태블릿, 보호자 앱
- **확인한 URL**: https://www.healthrecoverysolutions.com/ (페이지 확인)
- **확인 방법**: 페이지 확인. 내용이 얇음.
- **레이아웃·위험 색상 코딩·임계값·태블릿 UI**: 페이지에 서술 없음.
- **핵심 정보**
  - ClinicianConnect: "a patient management portal that integrates with your EHR"
  - 보호자용 "CaregiverConnect® mobile application"이 있다.
  - "Identify patients who are at-risk for adverse events through predictive analytics"
- **준수율**: 사례로 "86% daily patient adherence rate"를 제시한다. **일일 준수율을 대표 KPI로 쓴다**는 점은 확인했다.
- **우리 대시보드에 적용할 점**
  - 환자용(로봇)·임상의용·보호자용으로 앱을 나누는 구조를 참고한다. 우리는 보호자용 한 화면에 집중한다.
  - 상단 KPI 하나로 **"이번 주 돌봄 수행률 %"** 를 둔다. 복약 확인과 훈련 완료를 합산한 값이다. 이 부분은 (추정)이다.

---

#### 분야 4. 재활 / 운동 분석

##### R14. Hinge Health

- **분야**: 디지털 근골격 재활(운동치료 앱)
- **확인한 URL**
  - https://www.hingehealth.com/ (페이지 확인)
  - https://www.hingehealth.com/how-it-works/exercise-therapy/ (페이지 확인)
- **전체 레이아웃**: 서술 없음. 화면 내용 묘사도 없다.
  - 스크린샷 라벨로 "Sidebend"(운동 동작 화면)와 "Score Increase"(점수 상승 화면)만 확인했다.
- **핵심 정보**
  - "Most sessions take 15 minutes or less"
  - FAQ: 주 3회 이상, 15분 권장
  - "Movement analysis"로 가동성과 통증 수준을 추적하고 "celebrate milestones"
- **그래프·시각화**: "Score Increase" 라벨로 보아 점수 변화 중심 화면으로 **(추정)**. 실제 형태는 미확인.
- **실시간 피드백**: "Instant feedback on your exercise form" via "Audio and visual cues". TrueMotion은 "analyzes your range of motion, delivers real-time feedback, and tracks your progress"(홈페이지).
- **알림**: 서술 없음.
- **사용자 편의성**: 짧은 세션, 장소 무관, 전담 물리치료사가 붙는다.
- **우리 대시보드에 적용할 점**
  - 훈련 카드를 **"이번 주 3/3회 · 회당 평균 12분"** 처럼 *목표 대비 횟수*로 표시한다.
  - 마일스톤을 쓴다. 예: "첫 주 목표 달성", "발성 평균 +3dB".
  - 각 세션은 "점수 변화(이전 대비 ▲/▼)" 한 숫자로 요약한다.

##### R15. LSVT Companion / LSVT Coach (LSVT Global)

- **분야**: 파킨슨 발성 치료(LSVT LOUD) 보조 소프트웨어
- **확인한 URL**
  - https://www.movementdisorders.org/MDS/Application-Repository/LSVT-Companion.htm (페이지 확인)
  - https://www.lsvtglobal.com/ (페이지 확인, 앱 정보 거의 없음)
  - 홈 피드백 세부, 이름 변경(Coach), 1.0 dB SPL 정확도는 **검색 요약만 확인**했다.
- **확인 방법**: 페이지 확인 + 일부 검색 요약만 확인
- **레이아웃·리포트 내용**: 페이지에 서술 없음.
- **핵심 정보**
  - "provides calibrated sound pressure level (loudness) and fundamental frequency (pitch) measures"
  - 임상의용 에디션과, 홈 연습 및 결과 공유용 Client 에디션이 있다.
- **시각화**: (검색 요약만 확인) Client 에디션은 "interactive visual and auditory feedback"을 준다. 목표(음량·음높이·지속시간)에 못 미치면 계속하도록 격려 피드백을 준다.
- **사용자 편의성**: 데이터는 로컬에 저장하고, 임상의가 소유한다.
- **우리 대시보드에 적용할 점**
  - 발성 훈련은 **음량(dB), 지속시간(초), 목표 달성 여부** 세 수치로 표준화한다. LSVT 측정 축과 같다.
  - 우리 마이크는 보정되지 않았을 가능성이 크다. 그러니 수치 옆에 **"상대값(보정 안 됨)"** 라벨을 붙이는 것이 정직하다. 이 부분은 (추정, 우리 하드웨어 기준)이다.
  - 그래프는 세션별 막대에 **목표선**을 함께 그린다.

---

#### 분야 5. 로봇 플릿 / 원격조작 콘솔

##### R16. Boston Dynamics Orbit

- **분야**: Spot/Stretch 플릿 관리
- **확인한 URL**: https://bostondynamics.com/products/orbit/ (페이지 확인)
- **전체 레이아웃**
  - **지도 기반 대시보드**가 있다.
  - Site View는 "a clear visual history of your facility powered by 360° images captured by Spot"
- **핵심 정보**
  - 라이브 뷰
  - 미션 편집·스케줄
  - 원격 조작
  - 성능 요약
  - 엔터프라이즈용 "centralized dashboards that aggregate data from all sites"
- **그래프**: 시각·음향·열화상 점검 데이터를 "trend lines over time"으로 보여준다.
- **실시간 상태**: 라이브 뷰가 있다. 상태 필드는 서술 없음.
- **알림**: "automated in-product and email alerts", "Get real-time alerts when anomalies are detected and track trends over time"
- **사용자 편의성**: 현장에 가지 않고 과거 상태를 확인한다.
- **우리 대시보드에 적용할 점**
  - 알림 하나를 **"실시간 알림"과 "추세"** 두 가지로 연결한다. 예: 낙상 알림을 누르면 이번 주 낙상·위험 이벤트 추세로 이동.
  - 로봇 미션(보행 훈련 세션)의 **"성능 요약"** 을 세션 종료 직후 카드로 보여준다.

##### R17. InOrbit

- **분야**: 로봇 운영(RobOps) 콘솔
- **확인한 URL**: https://developer.inorbit.ai/docs (문서 확인, 앞 100,000자만 읽음)
- **확인 방법**: 문서 확인
- **전체 레이아웃**
  - 대시보드는 위젯으로 구성한다.
  - 플릿 위젯: `fleetStatus` ("The main widget to display the list of robots and their statuses (with Error, Warning, Ok)"), `incidentTimeline`, `incidentList`, `kpi`, `locations`
  - 로봇 위젯: `vitals`, `stateTransitions`, `actions`, `cameraWidget`, `missionTracker`, `diagnostics`, `auditLog`
- **실시간 상태**
  - "Each Status may take three values: OK, WARNING and ERROR."
  - CLI 예시에서 로봇마다 **online 상태와 last seen 시각**을 나열한다.
  - "the robot must be reported as 'online' before publishing any data"
- **알림·경고**
  - 인시던트 심각도는 `SEV 0`~`SEV 3`이며, "do not apply to `ok` states"
  - 채널: app, Slack, Google Chat, Opsgenie, webhook
  - 알림은 로봇 대시보드로 다시 링크된다.
  - 인시던트 목록에서 Time Capsule로 해당 시간 구간을 조사한다.
- **사용자 편의성**: 감사 로그(audit log)로 누가 무엇을 했는지 추적한다.
- **우리 대시보드에 적용할 점**
  - 로봇 상태를 **OK / 주의 / 오류 3값 + 온라인 여부 + 마지막 수신 시각**으로 고정한다.
  - `stateTransitions`처럼 **모드 변경 이력**(대기→보행훈련→대기)을 작은 타임라인으로 보여준다.
  - `auditLog`처럼 보호자가 보낸 명령도 기록한다.
  - 알림을 누르면 해당 시각의 로봇 상태로 이동하게 한다(Time Capsule 아이디어).

##### R18. Foxglove

- **분야**: 로보틱스 데이터 시각화
- **확인한 URL**
  - https://foxglove.dev/ (페이지 확인)
  - https://docs.foxglove.dev/docs/visualization/panels/diagnostics (문서 확인)
- **전체 레이아웃**: "20+ panels on one synchronized timeline". 3D, 카메라, 플롯을 하나의 재생 타임라인에 묶는다.
- **그래프**: 예시는 "Joint Torques" 다중 시리즈 플롯과 **"Gripper: command vs actual"** 플롯이다.
- **실시간 상태(Diagnostics 패널)**
  - 상태 4종: **OK / warn / error / stale**
  - "Stale timeout" 설정으로 "marked as stale if no new messages are received" (설정한 초 이후)
  - 최소 레벨 필터, 레벨순 정렬, 핀 고정을 지원한다.
  - 색상은 문서에 서술 없음.
- **라이브 vs 녹화**: "live WebSocket connections"와 기록 파일(MCAP 등)을 같은 UI에서 다룬다.
- **알림**: 해당 없음(분석 도구).
- **우리 대시보드에 적용할 점**
  - **"stale"을 오류와 별개 상태로** 둔다. 마지막 메시지 이후 N초가 지나면 값은 남기되 회색으로 바꾸고 "n초 전 값"을 표시한다.
  - **"명령 vs 실제(command vs actual)"** 비교를 명령 실행 UI에 쓴다. 예: 요청 BPM 90 / 실제 걸음 86.
  - 데이터 출처를 "실시간 / 기록 / 시뮬레이션"으로 구분해 카드마다 표시한다. Foxglove가 라이브와 녹화를 구분하는 것을 확장한 것이다.

##### R19. Formant

- **분야**: 로봇 플릿 관측·원격조작
- **확인한 URL**: https://formant.io/ → https://formant.ai/ 로 리디렉트되어 다시 가져옴 (페이지 확인)
- **확인 방법**: 페이지 확인. **UI 정보 없음.**
- **핵심 정보**: 포지셔닝 문구 "monitoring, intervention, evidence, and orchestration"과 사례 태그("FLEET OBSERVABILITY", "TELEOPERATION", "REMOTE DIAGNOSTICS")만 있다.
- **레이아웃·상태·알림**: 서술 없음.
- **우리 대시보드에 적용할 점**: 대시보드 기능을 **"관찰(monitoring) / 개입(intervention) / 기록(evidence)"** 3개 동사로 묶는 분류를 차용할 수 있다. 예: 탭 이름을 "지금 상태 / 로봇에게 요청 / 기록·리포트"로.

---

#### 분야 6. IoT 모니터링 대시보드

##### R20. Home Assistant

- **분야**: 스마트홈 대시보드
- **확인한 URL**
  - https://www.home-assistant.io/dashboards/ (페이지 확인)
  - https://www.home-assistant.io/dashboards/tile/ (문서 확인)
  - https://www.home-assistant.io/integrations/sensor/ (문서 확인)
  - https://www.home-assistant.io/docs/configuration/state_object/ (문서 확인)
- **전체 레이아웃**
  - "what you and your family see when you open the Home Assistant app"
  - 카드 기반이다. 기본 뷰는 **Sections**이고, Masonry, Panel, Sidebar 뷰도 있다.
  - 기본 대시보드는 "automatically generated from the devices you add"
- **핵심 정보(Tile 카드)**
  - 아이콘, 이름, 상태 3요소
  - `state_content`로 상태 대신 **last changed / last updated 시각**을 표시할 수 있다.
  - 시간 형식: relative, total, date, time, datetime
- **색상**: 활성 상태일 때 상태·도메인·장치 클래스에 따라 색을 정한다. 아이콘 뒤 원형 배경은 "탭 가능"을 뜻한다.
- **실시간 상태(어휘 정의가 핵심)**
  - `unavailable`: "The entity cannot provide its state right now." 장치나 서비스에 닿지 못하거나 통합이 설정되지 않은 경우다.
  - `unknown`: "The entity has no value for its state." 엔티티는 있으나 값이 없다.
  - 시간 필드 세 가지:
    - `last_changed`: 값이 바뀐 시각
    - `last_updated`: 값이나 속성이 바뀐 시각
    - `last_reported`: 바뀐 게 없어도 보고한 시각
  - Tile 카드 문서에는 unavailable을 어떻게 그리는지 서술이 없다.
- **사용자 편의성**: "a single tap dims the lights, starts your robot vacuum" 식으로 보기와 제어를 한 화면에 둔다. 가족 단위 사용을 가정한다.
- **우리 대시보드에 적용할 점**
  - **"연결 끊김(unavailable)"과 "값 없음(unknown)"을 다른 단어로** 표시한다.
  - 로봇 상태 카드는 "아이콘 + 이름 + 상태 + 상대시각(3분 전)" Tile 형식으로 통일한다.
  - 하트비트는 `last_reported` 개념으로, 모드 변경은 `last_changed`로 따로 보관한다. "모드: 대기(2시간째) · 마지막 신호 2초 전"처럼 쓴다.

##### R21. ThingsBoard

- **분야**: IoT 플랫폼, 기기 연결 상태
- **확인한 URL**: https://thingsboard.io/docs/user-guide/device-connectivity-status/ (문서 확인)
- **레이아웃**: 문서에 UI 렌더링 서술은 없다.
- **실시간 상태(판정 규칙)**
  - `DEFAULT_INACTIVITY_TIMEOUT` 기본 **600초** 동안 활동이 없으면 inactive
  - 상태 점검 주기 `DEFAULT_STATE_CHECK_INTERVAL`은 기본 **60초**
  - 기기별 `inactivityTimeout`으로 덮어쓸 수 있다.
  - 활동의 정의: 텔레메트리, 속성 업데이트, RPC 전송
  - 기록 필드: `lastActivityTime`, `lastConnectTime`, `lastDisconnectTime`, `inactivityAlarmTime`
  - "DEFAULT_INACTIVITY_TIMEOUT must be greater than the reporting period". 그렇지 않으면 정상 기기를 inactive로 잘못 판정한다.
- **우리 대시보드에 적용할 점**
  - 연결 판정 임계값을 **하트비트 주기의 배수로** 정하고 화면 범례에 적는다. 예: 하트비트 2초 → 10초 무응답이면 "지연", 30초면 "끊김".
  - 연결 이력(마지막 연결·끊김 시각)을 로봇 상세에 남긴다.

##### R22. Grafana

- **분야**: 관측 대시보드, 알림
- **확인한 URL**
  - https://grafana.com/docs/grafana/latest/alerting/fundamentals/alert-rule-evaluation/state-and-health/ (문서 확인)
  - https://grafana.com/docs/grafana/latest/dashboards/build-dashboards/best-practices/ (문서 확인)
- **전체 레이아웃(모범 사례)**
  - "A dashboard should tell a story or answer a question"
  - 일반 → 구체 순서
  - "Dashboards should reduce cognitive load, not add to it"
  - 값을 정규화한다(예: CPU를 %로).
  - RED 예시는 요청·오류를 왼쪽, 지연을 오른쪽에 두고, 행을 데이터 흐름 순서로 배치한다.
  - 문서에 "가장 중요한 것을 좌상단에"라는 문구는 **없었다**.
- **색**: "Blue means it's good, red means it's bad". 임계값으로 색을 강제한다.
- **실시간 상태(알림 상태 어휘)**
  - Normal / Pending / Alerting / **NoData** / **Error**
  - NoData: "the alert rule query runs successfully but returns no data points at all"
  - Error: "fails to evaluate its query"
  - NoData와 Error 처리 방식을 각각 설정할 수 있다(Set NoData / Alerting / Normal / Keep last state).
  - `grafana_state_reason`로 상태 사유를 남긴다(No Data, Error, Paused, MissingSeries 등).
- **알림**: Pending 기간을 두어 순간적인 튐을 걸러낸다.
- **우리 대시보드에 적용할 점**
  - **"데이터 없음(조회는 성공, 기록 0건)"과 "오류(조회 실패)"를 구분**한다. 예: "이번 주 발성 훈련 기록 없음"과 "훈련 기록을 불러오지 못함(서버 오류)"은 다른 문구, 다른 아이콘이어야 한다.
  - 각 상태 배지에 **사유(reason)** 를 툴팁 한 줄로 붙인다.
  - 낙상 감지는 즉시 알려야 하므로 Pending을 0으로 둔다. 배터리 저하는 Pending 1분 정도를 둔다. 이 부분은 (추정)이다.

##### R23. Datadog Monitors

- **분야**: 모니터링, 알림
- **확인한 URL**
  - https://docs.datadoghq.com/monitors/status/ (문서 확인)
  - https://docs.datadoghq.com/monitors/configuration/ (문서 확인)
- **전체 레이아웃(모니터 상태 페이지)**
  - 헤더: 상태, 타입, 생성일, 태그, 음소거 상태(예시 라벨 "Not Muted")
  - 그래프 섹션: Evaluated Data / Source Data / Transitions 토글
- **실시간 상태(데이터 누락 처리)**: "On missing data" 옵션은 4가지다.
  - Evaluate as zero / Show last known status
  - **Show NO DATA**
  - **Show NO DATA and notify**
  - Show OK
  - 한 번도 보고하지 않은 서비스는 알림을 보내지 않는다.
- **알림**
  - check alert는 OK / WARN / CRITICAL로 보고한다.
  - 복구 임계값(recovery threshold)을 둘 수 있다.
  - renotify: "let your team know when an issue is not resolved"
  - 헤더에서 Resolve하면 "temporarily changes the monitor status to OK until its next evaluation"
- **우리 대시보드에 적용할 점**
  - **데이터가 없을 때 0으로 그리지 않는다.** 0 대신 "데이터 없음"을 표시한다. Datadog은 이것을 선택 사항으로 두지만, 돌봄에서는 "복약 0회"와 "기록 없음"이 정반대 의미다.
  - 사용자가 수동으로 "해결"을 눌러도 **다음 수신 데이터로 다시 판정**된다는 개념을 적용한다. 예: 배터리 경고를 닫아도 여전히 15%면 다시 표시.
  - 미해결 알림은 재알림한다.

##### R24. AWS IoT Device Shadow

- **분야**: IoT 기기 상태 동기화, 명령 확인
- **확인한 URL**: https://docs.aws.amazon.com/iot/latest/developerguide/device-shadow-document.html (문서 확인)
- **레이아웃**: 해당 없음(API 문서).
- **핵심 개념**
  - `desired`: "The state properties and values requested to be updated in the device."
  - `reported`: "The state properties and values reported by the device."
  - `delta`: desired와 reported의 차이. **아직 반영되지 않은 요청**을 뜻한다.
  - `metadata` 타임스탬프로 속성별 "나이(age)"를 알 수 있다.
  - `clientToken`으로 요청과 응답을 짝짓는다.
  - `version`으로 오래된 업데이트를 거부한다.
  - `/accepted` 응답과 오류 응답(`code`, `message`)이 따로 있다.
- **우리 대시보드에 적용할 점(명령 실행 표시의 핵심 근거)**
  - 보호자가 "보행 훈련 시작"을 누르면 **요청한 모드(desired)와 로봇이 보고한 모드(reported)를 함께** 보여준다.
    - 둘이 다르면 "적용 대기 중"
    - 같아지면 "실행됨 ✓"
    - 오류 코드가 오면 "실패: 사유"
  - 명령마다 ID(clientToken)를 붙여 결과를 정확한 버튼 클릭과 연결한다.

##### R25. Atlassian Statuspage

- **분야**: 서비스 상태 페이지
- **확인한 URL**: https://support.atlassian.com/statuspage/docs/show-service-status-with-components/ (문서 확인)
- **상태 어휘**
  - **Operational / Degraded performance / Partial outage / Major outage / Under maintenance**
  - 색과 아이콘은 이 문서에 서술 없음.
- **알림**: "Only incidents trigger subscriber notifications". 컴포넌트 상태 변경만으로는 알림이 가지 않는다.
- **우리 대시보드에 적용할 점**
  - 로봇 기능별(낙상 감지 / 장애물 회피 / 음성 / 레이저 / 카메라) **컴포넌트 상태 목록**을 둔다. 예: "카메라 정상, 레이저 정상, 소나 일부 장애".
  - "부분 장애(Degraded)" 개념이 있어야 "로봇은 연결됐지만 카메라가 꺼져 낙상 감지 불가" 같은 상황을 표현할 수 있다.
  - 상태 변화 중 **보호자에게 알릴 것(인시던트)** 과 단순 표시를 분리한다.

---

#### 분야 7. 낙상 감지 / 응급 알림 서비스

##### R26. Apple Watch 넘어짐 감지

- **분야**: 웨어러블 낙상 감지 → 응급 연락
- **확인한 URL**: https://support.apple.com/en-us/108896 (페이지 확인)
- **흐름(단계별)**
  1. 강한 넘어짐 감지 → 손목 탭 + 알람 + "It looks like you've taken a hard fall."
  2. 사용자가 Close 또는 "I'm OK"로 해제할 수 있다.
  3. 움직임이 감지되면 자동 전화하지 않고 응답을 기다린다.
  4. 약 1분간 움직임이 없으면 **30초 카운트다운**을 시작한다. 탭과 점점 커지는 경고음이 함께 나오고, Cancel이 가능하다.
  5. 카운트다운이 끝나면 응급 서비스에 자동으로 전화한다. 슬라이더로 수동 호출도 할 수 있다.
  6. 통화가 연결되면 녹음 메시지와 위도·경도를 전달한다.
  7. 통화가 끝나면 **비상 연락처에 위치와 "넘어짐 감지, 응급 서비스 호출됨" 메시지**를 보낸다.
  8. 넘어짐을 건강 앱에 기록한다. 사용자가 "넘어지지 않았다"고 답하면 기록하지 않는다.
- **알림 등급**: 단계적 확대가 핵심이다. 사용자 확인 → 무응답 → 카운트다운 → 자동 호출 → 연락처 통보.
- **사용자 편의성**: 오탐을 사용자가 스스로 취소할 수 있다. 큰 버튼 두 개("I'm OK" / 긴급 슬라이더).
- **우리 대시보드에 적용할 점**
  - 낙상 알림을 **단계 진행 표시줄**로 보여준다: "감지됨 → 로봇이 음성으로 확인 중(30초) → 응답 없음 → 보호자 호출".
  - 환자가 괜찮다고 응답했으면(예: 머리 터치) "환자 응답: 괜찮음"으로 등급을 낮추고, 기록에는 **"오경보 가능"** 태그를 남긴다.
  - 단, 로봇의 음성 확인이나 머리 터치로 낙상을 취소하는 기능이 실제로 구현되어 있는지는 확인이 필요하다. 이 부분은 (추정)이다.

##### R27. Apple 건강 앱 · 복용약 기록

- **분야**: 복약 기록, 리마인더. 과제 목록 밖이지만 복약 표시의 기준 사례로 추가했다.
- **확인한 URL**: https://support.apple.com/en-ca/105064 (페이지 확인)
- **핵심 정보**
  - 상태는 **Taken / Skipped** 두 가지다.
  - Apple Watch에는 "Remind Me in 10 Minutes"도 있다.
  - 기록 이력: "review how frequently you took or skipped the medication"
- **알림**
  - 선택형 후속 알림: "if you haven't logged a medication 30 minutes after the initial notification"
  - "Critical alerts"는 이 페이지에 언급이 없다.
- **"미기록" 상태**: 별도 정의는 없다. 일정 형식이 지원되지 않을 때 "Schedule Unavailable" 라벨이 뜬다.
- **우리 대시보드에 적용할 점**
  - 복약 상태를 다음 다섯으로 나눈다.
    - **복용 확인**: 머리 터치
    - **응답 대기**: 알림 후 30분 이내
    - **미확인(놓침)**: 30분 경과, 응답 없음
    - **알림 불가**: 로봇 오프라인
    - **예정**
  - Apple이 30분을 후속 알림 기준으로 쓰므로 우리도 30분을 기본값으로 쓰고 범례에 적는다.
  - Apple에는 "Skipped"가 명시적으로 있지만, 우리 로봇은 터치만 받으므로 **"건너뜀"을 알 수 없다.** 따라서 "미확인"이라는 단어를 써야 한다. "안 먹음"이라고 단정하지 않는다.

##### R28. Medical Guardian

- **분야**: 개인 응급 호출(PERS)
- **확인한 URL**: https://www.medicalguardian.com/ (페이지 확인)
- **핵심 정보**
  - 버튼을 누르면 24/7 미국 모니터링 센터로 연결된다.
  - 센터는 이미 이름, 위치, 비상 연락처를 알고 있다.
  - 상황에 따라 EMS 또는 이웃·보호자·가족에게 연락한다.
- **낙상 감지**
  - "does not work 100% of the time". 가능하면 버튼을 누르라고 안내한다.
  - 가슴이나 허리 근처에 옷 바깥으로 착용하는 것을 권장한다.
- **보호자 앱**: 페이지에는 MyGuardian Member Portal만 나온다. 위치·배터리 등 표시 여부는 확인하지 못했다.
- **우리 대시보드에 적용할 점**
  - **감지 한계를 정직하게 표기**한다. 예: "카메라 시야 밖 낙상은 감지 못 함 · SOS 버튼/음성 사용 권장".
  - 평가자는 한계를 아는 팀을 더 신뢰한다. 이 부분은 (추정)이다.

##### R29. Aloe Care Health

- **분야**: 음성 허브 + 모바일 낙상 감지 + 보호자 앱
- **확인한 URL**: https://www.aloecare.com/ (페이지 확인)
- **핵심 정보**
  - The Hub: 4G, Wi-Fi 불필요, 배터리 백업
  - Mobile Companion 2: 낙상 감지, Live Locator
  - 모션 센서로 비정상 활동을 알린다.
  - 온도와 공기질(VOC/CO2) 알림
  - 보호자 앱: "Caregivers stay connected through the app", App-to-Hub 통화, **케어팀 무제한 사용자 공유**
- **알림 라우팅**: 24/7 응급센터가 "whether it's your family or emergency services"를 판단한다. 보호자와 센터 사이의 세부 라우팅은 서술 없음.
- **한계 표기**: "not guaranteed to detect all falls"
- **우리 대시보드에 적용할 점**
  - 보호자 **여러 명**이 같은 화면을 보는 상황을 전제로 하고, "누가 확인했는지"를 표시한다.
  - 로봇 자체 환경 정보(장애물 감지 횟수 등)는 2차 정보로 아래에 둔다.

##### R30. Lively (Lively Mobile2 / Lively Link)

- **분야**: 응급 호출 + 가족 앱
- **확인한 URL**: https://www.lively.com/ → https://shop.lively.com/ (페이지 확인)
- **확인 방법**: 페이지 확인. 내용이 얇음.
- **핵심 정보**
  - Urgent Response: "At the touch of a button, Urgent Response connects you to certified agents"
  - 가족 앱 Lively Link는 "keeps friends and family updated on your health and safety"
- **보호자 앱 세부(알림·위치·배터리)**: 페이지에 서술 없음.
- **우리 대시보드에 적용할 점**: 보호자 앱의 목적을 **"건강과 안전 소식을 가족에게"** 한 문장으로 정의하는 방식을 따른다. 우리 헤더 한 줄 설명의 톤 참고용이다.

---

### 2. 비교표

| # | 서비스 | 분야 | 확인 수준 | 상태 어휘 | 알림 등급/색 | 확인·에스컬레이션 | 시각화 | 우리가 가져갈 핵심 |
|---|---|---|---|---|---|---|---|---|
| R1 | StrivePD | PD | 페이지 + 앱스토어 | 서술 없음 | 전체 화면 복약 알람(무음 모드 무시) | 스누즈/기록/해제 | 증상 추세를 복약·활동과 나란히 | 복약 마커 + 훈련 결과 한 시간축 |
| R2 | PKG | PD | 논문 | 미착용 시간을 별도 지표로 | 진동 복약 알림 | 스와이프로 복용 확인 | 2분 단위 BKS/DKS, 목표값 BKS<25, DKS<9 | 알림 응답률 지표, 목표 범위 |
| R3 | Kinesia 360 | PD | 페이지 | "실시간 준수율" | 서술 없음 | 서술 없음 | 2분 점수 + 일일 요약 | 준수율을 1급 지표로 |
| R4 | Strolll | PD 재활 | 페이지(얇음) | 서술 없음 | 서술 없음 | 서술 없음 | "참여·진행" 추적 | 바닥 마커 없는 큐잉, 한 줄 가치 설명 |
| R5 | ElliQ | 노인 로봇 | 페이지 2개 | 마지막 활동 시각 | 통증·기분·수면 알림 | 서술 없음 | 서술 없음 | 첫 줄은 사람 상태 |
| R6 | Nobi | 노인 시설 | 페이지 | 서술 없음 | 직원 폰 메시지 | 누가·얼마나 빨리 응답했는지 기록 | 야간 리포트, 낙상 로그 | 감지→확인 시간 기록 |
| R7 | Vayyar Care | 노인 시설 | 페이지(얇음) | 서술 없음 | "Real-time Alerts" | 서술 없음 | ✔/✘ 비교표 | 프라이버시 ✔/✘ 아이콘 |
| R8 | CarePredict | 노인 시설 | 페이지(얇음) | 서술 없음 | 예측 알림 | 서술 없음 | 서술 없음 | 기록 = 무엇·누가·언제 |
| R9 | Sensara | 재택 | 페이지(얇음) | 서술 없음 | 알람(세부 없음) | 서술 없음 | 서술 없음 | "안심 + 조기 신호" 톤 |
| R10 | Philips 모니터 | 임상 | 매뉴얼(색 일부는 검색 요약) | INOP = 측정 불가 | 빨강 *** / 노랑 ** / INOP, 위치 고정 | 심각한 INOP는 끌 수 없음 | 알람 위치 구역화 | 환자 알림과 기기 문제 분리, 기호 병기 |
| R11 | Masimo SafetyNet | 임상 | 페이지(에스컬레이션 세부는 검색 요약) | 40명 동시 상태 | 서술 없음 | 자동 에스컬레이션, 모바일 앱 | 추세 데이터 | 전송→확인→해결, 재알림 |
| R12 | Current Health | 임상 RPM | 페이지 2개 | 라이브 갱신 | 간호사 트리아지 | 프로토콜별 에스컬레이션 | 발생→대응 시간, 알람량 | 주간 리포트에 대응 시간 |
| R13 | HRS | 임상 RPM | 페이지(얇음) | 서술 없음 | 서술 없음 | 서술 없음 | 일일 준수율 사례 | 상단 KPI = 수행률 |
| R14 | Hinge Health | 재활 | 페이지 2개 | 서술 없음 | 서술 없음 | 서술 없음 | "Score Increase", 주 3회·15분 | 목표 대비 횟수, 마일스톤 |
| R15 | LSVT Companion | 발성 재활 | 페이지(피드백은 검색 요약) | 서술 없음 | 목표 미달 격려(검색 요약) | 임상의 공유 | 음량(dB)·음높이 측정 | dB·지속·목표 3축, "보정 안 됨" 표기 |
| R16 | BD Orbit | 로봇 | 페이지 | 라이브 뷰 | 이상 감지 실시간·이메일 알림 | 서술 없음 | 지도, 추세선 | 알림 → 추세 연결 |
| R17 | InOrbit | 로봇 | 문서 | OK/WARNING/ERROR + online + last seen | SEV0~3 | 다채널, 대시보드 링크 | 상태 전이, 인시던트 타임라인 | 로봇 3값 + 마지막 수신, 감사 로그 |
| R18 | Foxglove | 로봇 | 페이지 + 문서 | OK/warn/error/**stale** | 해당 없음 | 해당 없음 | 동기화 타임라인, command vs actual | stale 분리, 명령 vs 실제 |
| R19 | Formant | 로봇 | 페이지(UI 없음) | 서술 없음 | 서술 없음 | 서술 없음 | 서술 없음 | 관찰/개입/기록 3분류 |
| R20 | Home Assistant | IoT | 문서 4개 | **unavailable vs unknown**, last_changed/updated/reported | 상태별 색 | 해당 없음 | Tile 카드 | 끊김과 값 없음 구분, Tile 형식 |
| R21 | ThingsBoard | IoT | 문서 | active/inactive (600초, 60초 점검) | Inactivity 이벤트 | 해당 없음 | 해당 없음 | 임계값은 하트비트 배수 |
| R22 | Grafana | IoT | 문서 2개 | Normal/Pending/Alerting/**NoData/Error** | 파랑=좋음, 빨강=나쁨 | Pending 기간 | 이야기 구조, 일반→구체 | 데이터 없음 vs 오류, 사유 표기 |
| R23 | Datadog | IoT | 문서 2개 | OK/WARN/CRITICAL/**NO DATA** | 경고/알림 | renotify, 수동 해결은 일시적 | 데이터·전이 토글 | 0으로 그리지 않기, 재알림 |
| R24 | AWS IoT Shadow | IoT | 문서 | desired/reported/delta, 타임스탬프 | 오류 문서(code/message) | clientToken 매칭 | 해당 없음 | 요청 vs 실제 상태 표시 |
| R25 | Statuspage | 상태 | 문서 | Operational/Degraded/Partial/Major/Maintenance | 서술 없음 | 인시던트만 알림 | 서술 없음 | 기능별 부분 장애 |
| R26 | Apple 넘어짐 감지 | 낙상 | 페이지 | 움직임 유무 판단 | 단계 확대(1분 → 30초) | 본인 취소 → 자동 호출 → 연락처 통보 | 해당 없음 | 낙상 진행 단계 표시줄 |
| R27 | Apple 건강 복용약 | 복약 | 페이지 | Taken/Skipped, Schedule Unavailable | 30분 후속 알림 | 10분 뒤 다시 알림(워치) | 복용 빈도 이력 | 5단계 복약 상태, 30분 기준 |
| R28 | Medical Guardian | 응급 | 페이지 | 서술 없음 | SOS → 모니터링 센터 | 센터가 EMS/가족 판단 | 서술 없음 | 감지 한계 정직 표기 |
| R29 | Aloe Care | 응급 | 페이지 | 서술 없음 | 낙상·활동·공기질 알림 | 응급센터 판단 | 서술 없음 | 다중 보호자 공유 |
| R30 | Lively | 응급 | 페이지(얇음) | 서술 없음 | Urgent Response | 상담원 연결 | 서술 없음 | 목적을 한 문장으로 |

---

### 3. 종합: PD-Dog 대시보드 설계 규칙

> 아래 규칙은 위 레퍼런스에서 **확인된 사실**을 근거로 우리 상황에 맞게 도출한 것이다. 근거는 괄호 안에 레퍼런스 번호로 적었다. 근거 없이 내가 판단한 부분은 (추정)으로 표시했다.

### 3.1 정보 위계: 위에서 아래로 "질문 순서"를 따른다

Grafana는 "A dashboard should tell a story or answer a question", "일반 → 구체"를 권한다(R22). 보호자와 평가자가 화면을 열며 던지는 질문은 다음 순서다.

1. **최상단 상황 배너(전체 폭, 한 줄)**: "지금 괜찮은가?"
   - 정상 예: `● 이상 없음 · 로봇 연결됨 · 마지막 신호 2초 전`
   - 긴급 예: `!!! 14:02 낙상 감지 — 확인 필요` (빨강, 확인 버튼)
   - 끊김 예: `◌ 로봇 연결 끊김 3분째 — 지금은 낙상을 감지할 수 없습니다` (INOP 개념, R10)
2. **확인이 필요한 알림 목록**: 미확인 알림만, 최신순. 확인된 것은 "기록"으로 내린다(R11, R17).
3. **오늘의 돌봄 체크**: 복약 3칸, 훈련 2칸을 한 줄 체크리스트로(R3, R13).
4. **로봇 상태(기기)**: 연결, 배터리, 현재 모드, 기능별 상태(R17, R20, R25).
5. **주간 리포트**: 추세, 목표 대비(R2, R14, R16).

"사람 → 돌봄 → 기기 → 기록" 순서다. ElliQ처럼 보호자 앱의 중심은 사람 상태다(R5). Philips처럼 기기 문제는 별도 구역에 둔다(R10).

### 3.2 상태 어휘: 5개 단어로 고정하고, 정의를 범례로 노출한다

성숙한 제품은 "끊김"과 "값 없음"과 "오래된 값"을 모두 다른 단어로 쓴다.

| 제품 | 끊김/도달 불가 | 값 없음 | 오래된 값 | 오류 |
|---|---|---|---|---|
| Home Assistant (R20) | `unavailable` | `unknown` | (last_reported로 판단) | - |
| Grafana (R22) | - | `NoData` (조회 성공, 데이터 0) | - | `Error` (조회 실패) |
| Datadog (R23) | - | `NO DATA` | "Show last known status" 옵션 | - |
| Foxglove (R18) | - | - | `stale` (설정 초 이후) | error |
| ThingsBoard (R21) | inactive (기본 600초) | - | lastActivityTime | - |
| InOrbit (R17) | online 여부 + last seen | - | - | ERROR |

**PD-Dog 상태 어휘(권장)**

| 상태 | 정의(범례에 그대로 노출) | 표시 | 값 처리 |
|---|---|---|---|
| **연결됨** | 마지막 신호 10초 이내 | 초록 ● + "연결됨" | 값 정상 표시 |
| **지연** | 마지막 신호 10~30초 전 | 노랑 ◐ + "지연 · 18초 전" | 값은 보이되 **회색 처리 + "18초 전 값"** (Foxglove stale) |
| **연결 끊김** | 30초 이상 무신호, 또는 소켓 종료 | 회색/보라 ◌ + "끊김 · 3분째" | 마지막 값을 흐리게 + "마지막 확인 14:02". **배터리 등을 현재값처럼 보이게 하지 않음** |
| **알 수 없음** | 대시보드 시작 후 아직 한 번도 수신하지 못함 | 점선 ○ + "확인 중…" | 값 자리에 "—" |
| **데이터 없음** | 연결은 정상이나 해당 기간 기록이 0건 | 빈 아이콘 + "이번 주 기록 없음" | **0으로 그리지 않음** (R23) |
| (별도) **불러오기 실패** | 서버·DB 조회 오류 | ⚠ + "불러오지 못함 · 다시 시도" | Grafana Error와 같음 (R22) |

- 10초와 30초는 예시다. 실제 하트비트 주기의 3~5배로 잡고 범례에 적는다. ThingsBoard는 타임아웃이 보고 주기보다 커야 오판이 없다고 경고한다(R21). 구체 수치는 (추정)이다.
- 시간은 Home Assistant Tile의 relative 형식처럼 **상대시각("3분 전")을 기본**으로 하고, 마우스를 올리면 절대시각을 보여준다(R20).

### 3.3 알림 등급과 색

Philips는 빨강/노랑/INOP 세 계열을 쓰고, 등급마다 **화면 위치와 기호(***, **)** 를 고정한다(R10). InOrbit은 SEV0~3을 쓴다(R17). Grafana는 "blue = good, red = bad"를 권한다(R22). 이를 바탕으로 다음과 같이 정한다.

| 등급 | 해당 이벤트 | 색 | 기호 | 위치·동작 | 확인(ack) |
|---|---|---|---|---|---|
| **긴급** | 낙상 감지, SOS | 빨강 | `!!!` | 최상단 배너 고정, 소리, 화면 테두리 강조 | **필수.** 확인 전에는 닫히지 않음. N분 미확인 시 재알림·2차 보호자(R11, R23) |
| **주의** | 복약 미확인(30분 경과), 배터리 20% 이하, 훈련 중단 | 주황/앰버 | `!!` | 알림 목록 상단 | 확인 버튼, 확인자·시각 기록 |
| **기기 이상** | 로봇 연결 끊김, 카메라·센서 오류 | **보라 또는 청록**. 환자 알림 색과 다르게 | `⚙` 또는 `INOP` | 로봇 구역 + 배너에 "감지 불가" 문구 | 원인 해소 전에는 사라지지 않음. 심각한 INOP는 끌 수 없음(R10) |
| **정보** | 훈련 완료, 복약 확인됨, 모드 변경 | 파랑/회색 | `i` | 활동 기록(타임라인) | 불필요 |

- **색만으로 구분하지 않는다**: 색, 기호, 텍스트를 항상 함께 쓴다(R10).
- **낙상 알림은 단계 진행 표시줄로**: `감지 → 로봇 음성 확인 중(30초) → 응답 없음 → 보호자 호출 → 확인됨(김OO, 14:05, 3분)`. Apple의 단계적 확대(R26)와 Nobi의 "who responded and how quickly"(R6)를 합친 것이다.
- 알림은 해당 시각의 로봇 상태로 링크한다(InOrbit Time Capsule, R17). 낙상 이벤트에는 키포인트 스냅샷을 붙인다. 이 부분은 (추정)으로, 구현 가능성을 확인해야 한다.

### 3.4 "기본 로봇 기능"과 "돌봄 전용 기능" 분리

- **근거**
  - Philips는 생리적 알람과 기술적 INOP를 별도 위치·색으로 분리한다(R10).
  - InOrbit은 로봇 상태(OK/WARNING/ERROR)와 인시던트를 분리한다(R17).
  - Statuspage는 컴포넌트 상태와 인시던트를 분리한다(R25).
- **규칙**: 화면을 두 구역으로 명확히 나눈다.
  - **왼쪽(넓게) · "돌봄"**: 환자 안전, 복약, 훈련. 보호자 언어로 쓴다("어머니", "약", "걷기 연습").
  - **오른쪽(좁게) · "로봇"**: 연결, 배터리, 모드, 기능별 상태. 기능별 상태 예: `카메라 ✓ / 레이저 ✓ / 거리센서 ✓ / 스피커 ✓ / 터치센서 ✓`
- **구역 사이에 "의존 관계" 한 줄**: 카메라가 꺼지면 돌봄 구역의 낙상 카드에 "카메라 꺼짐 → 낙상 감지 일시 중단"을 자동으로 표시한다. Statuspage의 "부분 장애"(R25) 개념이다.
- **장애물 회피(ToF/소나)**: 보호자에게는 2차 정보다. 로봇 구역 안에 "오늘 장애물 회피 12회" 정도로만 표시한다.

### 3.5 명령 실행 성공/실패 표시

AWS IoT Shadow의 desired / reported / delta와 clientToken(R24), Foxglove의 "command vs actual"(R18), InOrbit의 audit log(R17)를 근거로 한다.

- **버튼을 누른 뒤 상태 4단계**
  1. `보내는 중…` (스피너)
  2. `로봇이 받음` (ack 수신)
  3. `실행됨 ✓` (로봇이 보고한 모드가 요청과 일치)
  4. 다음 중 하나:
     - `실패 ✕ — 사유` (예: "배터리 부족으로 훈련 시작 불가")
     - `응답 없음 ⏱ — 10초 내 응답 없음, 연결 확인` (시간 초과)
- **요청과 실제를 나란히 보여준다**: `요청: 보행 훈련 (90 BPM) / 현재: 대기 → 적용 대기 중`. 둘이 같아지면 하나로 합친다.
- **낙관적 UI 금지**: 버튼을 누르자마자 "보행 훈련 중"으로 바꾸지 않는다. 로봇이 보고해야 바뀐다. Datadog의 수동 해결도 다음 평가에서 다시 판정된다(R23).
- **명령 기록**: "14:10 김OO 보행 훈련 시작 요청 → 14:10:02 실행됨"을 활동 기록에 남긴다(R17 auditLog).
- 로봇이 끊긴 상태에서는 제어 버튼을 **비활성화하고 이유를 표시**한다("로봇 연결 끊김 — 명령을 보낼 수 없음"). 이 부분은 (추정)이다.

### 3.6 데모·시뮬레이션 데이터와 실제 데이터 구분

- **근거의 한계**: 확인한 레퍼런스 중 "데모 데이터 표시"를 직접 서술한 곳은 없었다. 아래는 Foxglove가 **라이브 연결과 기록 파일을 같은 UI에서 출처별로 다루는 방식**(R18)과 Grafana의 "사유(state_reason) 표기"(R22)를 확장한 **(추정)** 규칙이다.
- **규칙**
  - **전역 배지**: 헤더 우측에 데이터 모드를 항상 표시한다.
    - `● 실제 로봇` (초록)
    - `◆ 시뮬레이션` (보라)
    - `▶ 기록 재생` (회색)
  - 시뮬레이션 모드에서는 **화면 상단 얇은 띠**로 "시뮬레이션 데이터입니다 — 실제 환자 정보가 아닙니다"를 고정한다.
  - **카드 단위 출처 표기**: 일부만 가짜인 경우(예: 주간 리포트만 샘플)에는 해당 카드 모서리에 `샘플` 태그를 단다. 차트는 **빗금 패턴 또는 점선**으로 그린다.
  - 시뮬레이션 알림은 문구 앞에 `[시뮬레이션]`을 붙인다. 실수로 실제 보호자에게 전송되는 일을 막는 의미도 있다.
  - 평가자 데모용으로 "실제 로봇 ↔ 시뮬레이션" 토글을 두되, 바꿀 때 **확인 대화상자**를 띄운다.

### 3.7 복약 순응도 표시

- **근거**
  - PKG: 진동 알림 → 스와이프 확인, "reminder compliance" 별도 산출, 미착용 시간 별도 산출(R2)
  - Apple: Taken/Skipped, **30분** 후속 알림, 10분 뒤 다시 알림(R27)
  - StrivePD: 전체 화면 알람, 스누즈(R1)
  - Kinesia: 실시간 준수율(R3)
- **상태 5종(색 + 아이콘 + 단어)**

| 상태 | 정의 | 아이콘·색 |
|---|---|---|
| **복용 확인** | 알림 후 환자가 로봇 머리를 터치함 | ✓ 초록 |
| **응답 대기** | 알림 후 30분 이내, 아직 터치 없음 | ⏳ 파랑 |
| **미확인** | 30분 경과, 터치 없음 → 주의 알림 | ✕ 주황 (빨강 아님. 놓친 것이 확실하지 않으므로) |
| **알림 못 함** | 예정 시각에 로봇이 꺼져 있었거나 끊김 | ◌ 회색 빗금. "로봇 꺼짐" 툴팁 |
| **예정** | 아직 시간이 안 됨 | ○ 빈 원 |

- **단어 선택**: "안 먹음"이나 "건너뜀"이라고 쓰지 않는다. 우리 시스템은 터치만 감지하므로 **"미확인"** 이 정직하다(R27과 비교).
- **오늘 화면**: `오전 8시 ✓ · 오후 1시 ⏳ · 오후 7시 ○`
- **주간 화면**: 7일 × 복용 시각 **점 격자**(행 = 시각, 열 = 요일). 하단 요약은 `응답률 18/21 (86%) · 알림 못 함 1회`. 분모에서 "알림 못 함"을 빼고 따로 보여준다(PKG의 미착용 분리 원칙).

### 3.8 훈련 세션 표시

- **근거**
  - Hinge: "15 minutes or less", 주 3회 권장, "Score Increase", 마일스톤(R14)
  - LSVT: 음량(dB SPL)·음높이 측정, 목표 미달 시 격려(R15)
  - PKG: 목표값 대비 판단(R2)
  - Orbit: 성능 요약 + 추세(R16)
- **주간 목표 진행**: 훈련 종류별로 `걷기 연습 3/5회 ▮▮▮▯▯`, `발성 연습 2/5회 ▮▮▯▯▯`. 링 차트보다 **칸 채우기**가 노인과 보호자에게 더 읽기 쉽다. 이 부분은 (추정)이다.
- **세션 카드(종료 직후, 한 줄)**
  - 걷기: `14:10 · 12분 · 리듬 90 BPM · 걸음 640 · 멈칫(동결) 2회 · 지난번 대비 ▼1회`
  - 발성: `16:00 · 8분 · 평균 음량 72 dB(상대값) · 최장 발성 9초 · 목표 달성 4/6`
- **추세 차트**: 세션별 막대 + **목표선 또는 목표 범위 음영**. 목표 안이면 파랑, 밖이면 주황(Grafana 색 원칙, R22).
- **진행 중 상태**: "걷기 연습 진행 중 · 6분 경과 · 로봇 레이저 켜짐"을 상단 배너 옆에 표시한다.
- **기록 없음**: 0이 아니라 "이번 주 발성 연습 기록 없음"(3.2절).

### 3.9 노인·보호자 접근성

- **근거**
  - Philips: 색 + 기호 + 위치 3중 부호화(R10)
  - Home Assistant: 아이콘 + 이름 + 상태 Tile(R20)
  - Sensara: "Toegankelijke en gebruiksvriendelijke apps"(R9)
  - ElliQ: 사전 설정, 전원과 Wi-Fi만 필요(R5)
- **규칙**: 수치는 (추정)이며, 일반적인 웹 접근성 관행에 기반한다. 이번 리서치에서 WCAG 원문은 확인하지 않았다.
  - **본문 18px 이상**, 핵심 숫자(배터리, 응답률) 32px 이상, 버튼 최소 높이 48px
  - 텍스트 명도 대비 4.5:1 이상. 상태색 위의 글자는 흰색 대신 진한 색을 검토한다.
  - **아이콘 + 단어 + 색을 항상 함께** 쓴다. 색맹 사용자도 `!!!`, `✓`, `✕`, `◌`로 구분할 수 있어야 한다.
  - 전문용어 대신 생활어를 쓴다.
    - "FoG" → "발 얼어붙음(멈칫)"
    - "phonation" → "목소리 연습"
    - "heartbeat" → "마지막 신호"
  - 한 화면에 문장은 최대 1줄. 설명은 `?` 아이콘 툴팁으로 숨긴다. 멘토 피드백 대응이다.
  - 긴급 알림은 화면과 소리 둘 다로 낸다. 확인 버튼은 크게 하나만 둔다(Apple "I'm OK"의 단순성, R26).

### 3.10 데모·평가자 온보딩: 한눈에 자기소개하는 법

- **근거(실제 제품의 한 줄 설명)**
  - Masimo: "supplemental monitoring and clinician notification system"(R11)
  - Home Assistant: "what you and your family see when you open the app"(R20)
  - Nobi: "Supported, not watched"(R6)
  - Lively: "keeps friends and family updated on your health and safety"(R30)
  - Vayyar: ✔/✘ 비교표(R7)
  - Strolll: "Create programs, put on the glasses, and start"(R4)
  - Formant: 관찰/개입/기록(R19)
- **규칙**
  - **헤더 한 줄(주어 + 대상 + 가치)**: 예시 "PD-Dog 보호자 화면 — 파킨슨 환자 곁의 로봇이 낙상을 지켜보고, 걷기·목소리 연습과 약 시간을 돕습니다."
  - **기능 아이콘 4개 = 카드 4개**: `🛡 낙상 감지` `🚶 걷기 연습` `🗣 목소리 연습` `💊 약 알림`. 헤더 아이콘을 누르면 해당 카드로 스크롤한다. 이모지 대신 SVG 아이콘을 권장한다.
  - **"처음 보시나요?" 3단계 투어(30초)**: "① 위 띠가 지금 상태 ② 가운데가 오늘 돌봄 ③ 오른쪽이 로봇 상태". 한 번 닫으면 다시 뜨지 않게 한다(localStorage).
  - **상태 범례 상시 노출**: 화면 하단에 `● 연결됨 ◐ 지연 ◌ 끊김 ○ 확인 중 — 데이터 없음` 한 줄을 둔다.
  - **평가자용 "시나리오 버튼"(시뮬레이션 모드 전용)**: `낙상 발생시키기` `약 시간 만들기` `훈련 시작`. 누르면 3.3절의 단계 표시줄이 실제로 흘러가는 것을 보여준다. 이 부분은 (추정)이다. 설명보다 **보여주기**가 평가에 유리하다.
  - **한계 표기 1줄**: "카메라 시야 밖 낙상은 감지하지 못할 수 있습니다". Medical Guardian과 Aloe Care도 감지 한계를 명시한다(R28, R29).

---

### 4. 상위 10개 설계 규칙 (요약)

1. **최상단은 "지금 괜찮은가" 한 줄 배너**: 정상, 긴급(낙상/SOS), 로봇 끊김(=감지 불가)의 세 경우만 표시한다(R22, R10, R5).
2. **상태 어휘 5종을 고정하고 범례에 정의를 적는다**: 연결됨 / 지연 / 연결 끊김 / 알 수 없음(아직 미수신) / 데이터 없음. 조회 실패는 별도로 둔다(R20, R22, R23, R18, R21).
3. **오래된 값은 지우지 말고 회색 + "n분 전 값"으로**, 기록이 없으면 **0이 아니라 "기록 없음"** 으로 표시한다(R18, R23).
4. **알림 4등급**: 긴급(빨강 `!!!`, 확인 필수, 미확인 시 재알림) / 주의(주황 `!!`) / 기기 이상(보라·청록 `⚙`, 환자 알림과 분리) / 정보(파랑·회색). 색, 기호, 단어를 항상 함께 쓴다(R10, R11, R17).
5. **낙상 알림은 단계 진행 표시줄 + 확인자·소요시간 기록**: 감지 → 음성 확인 → 보호자 호출 → 확인(누가, 몇 분)(R26, R6, R11).
6. **화면을 "돌봄(사람)"과 "로봇(기기)" 두 구역으로 분리**하고, 기기 장애가 돌봄 기능에 주는 영향을 한 줄로 연결한다. 예: "카메라 꺼짐 → 낙상 감지 중단"(R10, R25, R17).
7. **명령은 요청 vs 실제로 표시**한다: 보내는 중 → 받음 → 실행됨 ✓ / 실패 ✕(사유) / 응답 없음 ⏱. 로봇 보고 전에는 상태를 바꾸지 않는다(R24, R18, R23).
8. **복약 5상태**: 복용 확인 ✓ / 응답 대기 ⏳ / 미확인 ✕(30분 경과) / 알림 못 함 ◌(로봇 꺼짐) / 예정 ○. "안 먹음"이라고 단정하지 않고, 응답률에서 "알림 못 함"은 분리한다(R2, R27, R1).
9. **훈련은 "목표 대비 횟수(3/5회)" + 세션 한 줄 요약 + 목표선 있는 추세 차트**로 보여준다(R14, R15, R2).
10. **한 줄 자기소개 + 기능 아이콘 4개 + 데모 모드 상시 배지·띠 + 평가자용 시나리오 버튼**. 설명 문장은 툴팁으로 숨긴다. 본문 18px 이상, 아이콘·단어·색을 함께 쓴다(R11, R20, R6, R18).

---

### 부록 A. 확인 실패 / 제외 목록 (정직성 기록)

| 대상 | 시도 URL | 결과 | 처리 |
|---|---|---|---|
| Rune Labs StrivePD 전용 페이지 | https://www.runelabs.io/strivepd | 404 | strive.group과 앱스토어로 대체(R1) |
| PKG 제조사 | https://www.globalkineticscorporation.com/ | 도메인 정지 페이지 | 논문으로 대체(R2) |
| Masimo UniView | https://www.masimo.com/hospital-automation/uniview/ | 403 | masimo.co.uk/safetynet으로 대체(R11) |
| Philips IntelliVue MP40/50 매뉴얼 | manualmachine.com | 403 | V24CT 매뉴얼 페이지로 대체. INOP 색(light blue)은 **검색 요약만 확인** |
| SafelyYou | https://www.safely-you.com/ | 403 | **제외** |
| Sword Health | https://www.swordhealth.com/, /solutions/thrive, https://swordhealth.com/ | 429 (요청 과다) 3회 | **제외** |
| Wyze (낙상) | wyze.com 제품 페이지 | 429 | **제외** |
| Kami Fall Detect | https://www.kami.ai/fall-detect | 연결 거부 | **제외** |
| Charco CUE1 | https://charconeurotech.co.uk/ | TLS 인증서 오류 | **제외** |
| Unitree 앱 | https://www.unitree.com/app/ | 404 | **제외** |
| Neofect Smart Glove | https://www.neofect.com/us/smart-glove | 다른 도메인으로 리디렉트(따라가지 않음) | **제외** |
| Kaia Health | https://kaiahealth.com/ | 페이지는 열렸으나 앱 기능 서술 없음 | **제외** |
| mPower | https://parkinsonmpower.org/ | 제목("mPower 2.0")만 있고 본문 없음 | **제외** |
| Alarm.com Wellness | https://www.alarm.com/wellness | 지역 페이지로 리디렉트(따라가지 않음) | **제외** |
| LSVT Coach 홈 피드백 세부 | (검색) | **검색 요약만 확인** | R15에 표기 |
| Masimo 에스컬레이션 특허 | (검색) | **검색 요약만 확인** | R11에 표기 |

**미시도 항목(시간 관계)**: Medtronic, ParkinsonNet, Gyenno, Hippocratic AI, Electronic Caregiver Addison, Biofourmis, Epic, Reflexion, Hocoma, Clearpath(OTTO 페이지는 확인했으나 UI 서술 없음), Freedom Robotics, Bay Alarm, Life Alert

**OTTO Fleet Manager**(https://ottomotors.com/fleet-manager/)는 페이지를 열었지만 UI 서술이 없어 본문 레퍼런스에서 뺐다. 페이지에 있는 내용은 "comprehensive, interactive dashboards", "live production data"와 배터리 기반 작업 배정뿐이다.
