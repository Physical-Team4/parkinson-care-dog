// Model — DB 행(docs/db.md) → 화면 값, 입력 검증, 상태 판단. 순수 함수만 (DOM·네트워크 없음 → node로 테스트)

// ── 팀 설계 값 (db/migrations 001 CHECK, esp32/config.py, docs/db.md) ──
export const LIMITS = {
  BPM_MIN: 50, BPM_MAX: 110,                // settings.target_bpm, esp32 BPM_MIN/MAX (D-023)
  FOLLOW_MIN: 50, FOLLOW_MAX: 300,          // settings.follow_limit_cm
  DB_MIN: 50, DB_MAX: 90,                   // settings.target_db
  DOSES_MIN: 1, DOSES_MAX: 8,               // medication_schedule 트리거
  DOSE_NAME_MAX: 20,
  NOTE_MAX: 200,                            // alerts.ack_note
  ONLINE_WINDOW_S: 10,                      // robot_latest.connected (status 2초 주기)
  OFFLINE_AFTER_S: 30,                      // 이보다 오래 신호가 없어야 "연결 끊김" (db 006 alert_rules.after_seconds와 같게)
  MED_CONFIRM_MIN: 30,                      // F1: 30분 미확인 → 알림
};
export const DELAY_MS = 60_000;             // 발생→도착이 이보다 늦으면 "로봇 대기열에서 늦게 도착"
export const ALERTS_SHOWN = 5;              // 메인 화면 알람 카드·기록 표에 기본으로 보이는 개수 (나머지는 펼쳐 보기)

// ── F3 리듬 큐잉: 박자는 대시보드에서 조절하지 않는다 (2026-11-30 팀 요청) ──
// 고정 박자 50 BPM (D-023, 2026-12-03: mainboard.py RHYTHM_BPM=50. ESP32·Pi·DB 기본값과 같음, 허용 50~110).
export const RHYTHM_FIXED_BPM = 50;

// ── F4 발성 훈련 ── 지금은 측정 없는 음성 안내형 (D-016). 측정형을 되살리면 mode만 "measure"로.
//   measure일 때만: 목표 dB 설정·7일 dB 그래프·목표 달성 표시를 켠다. 목표 기준(dB·유지 시간·횟수)은 팀 협의 전.
//   dB 단위: voice_sessions.peak_db는 "보정한 dB SPL 추정치" 자리다. 소음계 보정 전 dBFS를 소음계 dB처럼 보이면 안 된다.
export const F4 = {
  mode: "guide",                 // "guide" (D-016, 측정 없음) | "measure" (보류, PR #64)
  decision: "D-016",
  calibrated: false,             // 소음계 보정(calibration_offset_db)을 했는지. false면 dB 값에 "보정 전" 표시
};

// 알람 source → 화면 이름. 등급은 alerts.severity가 기준 (없으면 level)
export const KIND = {
  camera:            {name: "쓰러짐 감지 (넘어지는 동작)", title: "쓰러짐 감지!",   icon: "🧍", level: "crit"},
  no_motion:         {name: "움직임 없음",          title: "움직임 없음!",     icon: "⏸️", level: "crit"},
  touch:             {name: "위급 신고 (터치)",     title: "위급 신고!",       icon: "🆘", level: "crit"},
  voice:             {name: '위급 신고 ("도와줘")', title: "위급 신고!",       icon: "🆘", level: "crit"},
  medication_missed: {name: "복약 미확인",          title: "복약 미확인",      icon: "💊", level: "warn"},
  battery_low:       {name: "배터리 부족",          title: "로봇 배터리 부족", icon: "🔋", level: "warn"},
  robot_tipped:      {name: "로봇 넘어짐",          title: "로봇이 넘어졌어요", icon: "🐕", level: "warn"},
  overheat:          {name: "과열",                title: "라즈베리파이 과열", icon: "🌡️", level: "warn"},
  disconnected:      {name: "로봇 연결 끊김",       title: "로봇 연결 끊김",   icon: "📶", level: "warn"},
  nav_lost:          {name: "로봇 길 잃음",         title: "로봇이 길을 잃었어요", icon: "🧭", level: "warn"},   // M6: 7분 못 찾음·경로 없음
  test:              {name: "테스트",               title: "테스트 알람",      icon: "🧪", level: "crit"},   // Mock 전용
};
export const kind = s => KIND[s] || {name: s, title: "알람", icon: "⚠️", level: "crit"};
export const CRIT_SOURCES = ["camera", "no_motion", "touch", "voice"];

export const MODE_LABEL = {   // docs/serial-protocol.md mode (+ 기존 대시보드 명세의 값)
  idle: "대기", walking: "보행 훈련 중", paused: "기다리는 중 (사용자가 멀어짐)", medication: "복약 알림 중",
  alarm: "경보 중", voice: "발성 훈련 안내 중", approaching: "환자에게 가는 중", charging: "충전 중",
  navigating: "이동 중",      // 마커 보고 걷는 중 (ESP32 nav_move, docs/navigation.md)
};

const ms = iso => (iso ? Date.parse(iso) : NaN);

// ── 알람 ──
export function levelOf(row){
  if (row.severity === "critical") return "crit";
  if (row.severity === "warning") return "warn";
  return kind(row.source).level;
}

/** alerts 행 → 화면 이벤트 (기존 화면 코드가 쓰던 이름 유지: created_at·status·note) */
export function toEvent(row){
  const occurred = ms(row.occurred_at), received = ms(row.received_at);
  const delay = Number.isFinite(occurred) && Number.isFinite(received) ? received - occurred : 0;
  return {
    id: row.id, source: row.source, level: levelOf(row), confidence: row.confidence ?? null,
    created_at: row.occurred_at, received_at: row.received_at, last_seen_at: row.last_seen_at || row.occurred_at,
    merged_count: row.merged_count || 1,
    status: row.acknowledged_at ? "acknowledged" : "new",
    acknowledged_at: row.acknowledged_at || null, note: row.ack_note || "",
    delayed_ms: delay > DELAY_MS ? delay : 0,
    simulated: !!row.simulated,
  };
}

/** id 기준으로 합쳐서 중복 없이 최신순. 같은 id가 여러 번 와도(폴링 + Realtime) 1건 */
export function mergeAlerts(byId, rows){
  for (const r of rows || []) if (r && r.id != null) byId.set(r.id, {...(byId.get(r.id) || {}), ...r});
  return [...byId.values()].map(toEvent).sort((a, b) => ms(b.created_at) - ms(a.created_at) || b.id - a.id);
}

export function alertsView(events, limit = 50){
  const open = events.filter(e => e.status === "new");
  const recent = events.slice(0, limit);
  const shown = [...recent, ...open.filter(e => !recent.includes(e))];   // 오래된 미확인도 빠지지 않게
  return {events: shown, unacknowledged: open.length};
}

/** 메인 화면에 보일 목록: 최신순 앞 n개 + 숨긴 개수. 데이터는 지우지 않는다 (전체 펼치기·리포트에서 볼 수 있음) */
export function firstN(list, n = ALERTS_SHOWN){
  const sorted = [...(list || [])].sort((a, b) => ms(b.created_at) - ms(a.created_at) || b.id - a.id);
  return {shown: sorted.slice(0, n), hidden: Math.max(0, sorted.length - n), all: sorted};
}

// ── 로봇 상태 ──
/**
 * robot_latest 행 → {status, link, online, delayed, age_seconds}
 *   link: "online" (10초 안) | "delayed" (10~30초, 잠깐 늦음 — 끊김으로 보지 않음) | "offline" (30초 넘게 없음) | null (대시보드가 조회 실패)
 *   online: delayed까지 true (일시 지연으로 "끊김"과 "다시 연결됨"이 반복 표시되지 않게). 조회 실패면 null
 *   age_seconds: 서버 시계 기준 (db 006 robot_latest.age_seconds). 006 적용 전이면 이 PC 시계로 계산
 */
export function robotView(latest, nowMs, fetchOk = true){
  if (!fetchOk) return {status: latest || null, link: null, online: null, delayed: false, age_seconds: null};
  if (!latest) return {status: null, link: "offline", online: false, delayed: false, age_seconds: null};
  const serverAge = has(latest.age_seconds) ? Number(latest.age_seconds) : NaN;
  const age = Number.isFinite(serverAge) ? Math.max(0, serverAge) : Math.max(0, (nowMs - ms(latest.received_at)) / 1000);
  let link;
  if (latest.connected === true) link = "online";                       // 서버가 10초 안이라고 판단 (PC 시계 무관)
  else if (age <= LIMITS.ONLINE_WINDOW_S) link = typeof latest.connected === "boolean" ? "delayed" : "online";
  else link = age <= LIMITS.OFFLINE_AFTER_S ? "delayed" : "offline";
  return {status: latest, link, online: link !== "offline", delayed: link === "delayed", age_seconds: age};
}

/** 표시용: null/undefined는 "데이터 없음"과 0을 구분 */
export const has = v => v !== null && v !== undefined;

/**
 * 연결 항목별 표시 값. 받지 못한 값은 측정값처럼 보이지 않게 "미연동"/"데이터 없음".
 * 로봇 신호가 끊기면(offline·조회 실패) 배터리·충전은 "지금 값"으로 보이지 않게 한다 (마지막 값은 last로 따로).
 *   dogCharging: MechDog 충전. ESP32에 충전 신호선이 없어 전압이 LiPo 최대(8.9V)를 넘을 때 mode "charging"으로만 알려 온다
 *     (2026-12-03부터 ESP32 쪽 추정이 기본 꺼짐 DOG_BATTERY_CHARGE_DETECT → 지금은 charging이 오지 않음)
 *                → "외부 전원 감지"로 표시 (충전 완료·충전 중 구분 불가, docs/todo.md "MechDog 충전 감지")
 *   piCharging: 라즈베리파이 X1200 충전기 연결 여부 (pi_charging, GPIO6)
 *   ESP32 응답 중인데 잔량 null이고 충전도 아니면 = 전압을 못 잼 (ADC 포화 12600·12660mV 등, 2026-12-01·03) → 잔량·충전 둘 다 "측정 불가"
 */
export function connectionRows(view){
  const s = view.status, on = view.online;
  if (!s) return {pi: ["never", "아직 신호 없음"], esp: ["unknown", "알 수 없음"], mode: "-", dogBattery: ["none", "데이터 없음"],
                  piBattery: ["none", "데이터 없음"], dogCharging: ["none", "데이터 없음"], piCharging: ["none", "데이터 없음"],
                  last: null};
  const stale = on !== true;
  const espFresh = !stale && s.esp32_ok === true;            // ESP32 값(배터리·모드)이 지금 것인지
  const lost = on === null ? "확인 불가 (대시보드 인터넷 끊김)" : "알 수 없음 (로봇 신호 끊김)";
  const delayed = view.delayed ? ` · 신호 ${Math.round(view.age_seconds)}초 지연` : "";
  return {
    pi: on === null ? ["unknown", "확인 불가 (대시보드 인터넷 끊김)"] : view.delayed ? ["warn", `응답 지연 (${Math.round(view.age_seconds)}초)`]
      : on ? ["ok", "응답 중"] : ["off", "끊김"],
    esp: stale ? ["unknown", lost] : s.esp32_ok ? ["ok", "응답 중"] : ["off", "응답 없음"],
    mode: stale ? "-" : (MODE_LABEL[s.mode] || (s.mode ? s.mode : "데이터 없음")),
    dogBattery: stale ? ["none", lost]
      : !s.esp32_ok ? ["none", "알 수 없음 (MechDog 응답 없음)"]
      : has(s.dog_battery_pct) ? ["value", Math.round(s.dog_battery_pct), delayed]
      : s.mode === "charging" ? ["none", "외부 전원 연결 중이라 잔량 측정 불가"]
      : ["none", "측정 불가 (배터리 전압을 읽지 못함)"],
    piBattery: stale ? ["none", lost] : has(s.pi_battery_pct) ? ["value", Math.round(s.pi_battery_pct), delayed] : ["none", "측정 안 됨 (X1200 미연결)"],
    dogCharging: !espFresh ? ["none", stale ? lost : "알 수 없음 (MechDog 응답 없음)"]
      : s.mode === "charging" ? ["on", "🔌 충전 중 (외부 전원 감지)"]
      : s.mode === "idle" && !has(s.dog_battery_pct) ? ["none", "확인 불가 (배터리 전압 측정 불가)"]
      : s.mode === "idle" ? ["off", "충전기 감지 안 됨"]
      : ["none", "확인 불가 (" + (MODE_LABEL[s.mode] || s.mode || "다른 동작") + " — 이때는 충전 여부를 안 보냄)"],
    piCharging: stale ? ["none", lost]
      : s.pi_charging === true ? ["on", "충전기 연결됨 ⚡"] : s.pi_charging === false ? ["off", "충전기 없음"] : ["none", "데이터 없음 (X1200 미설정)"],
    // 끊겼을 때 참고용 마지막 값 (지금 값처럼 보이지 않게 따로)
    last: stale && (has(s.dog_battery_pct) || has(s.pi_battery_pct))
      ? {dog: has(s.dog_battery_pct) ? Math.round(s.dog_battery_pct) : null, pi: has(s.pi_battery_pct) ? Math.round(s.pi_battery_pct) : null,
         at: s.received_at} : null,
  };
}

// ── 오프라인·동기화 ──
/**
 * dashboardOnline: 대시보드가 Supabase에 닿는지, robot: robotView 결과, events: 화면 이벤트
 * 반환 {state, title, detail, delayedCount}
 */
export function syncView({dashboardOnline, robot, events, nowMs}){
  const dayAgo = nowMs - 24 * 3600 * 1000;
  const delayed = (events || []).filter(e => e.delayed_ms && ms(e.received_at) >= dayAgo);
  if (!dashboardOnline)
    return {state: "dashboard_offline", title: "대시보드 인터넷 끊김",
            detail: "마지막으로 받은 내용을 보여주는 중이에요. 연결되면 자동으로 새로 받아요.", delayedCount: delayed.length};
  if (!robot.status)
    return {state: "never", title: "로봇 신호를 받은 적 없음", detail: "로봇(라즈베리파이)이 켜지고 인터넷에 연결되면 표시돼요.",
            delayedCount: delayed.length};
  if (!robot.online)
    return {state: "robot_offline", title: "로봇 오프라인",
            detail: "로봇이 알람·훈련 기록을 내부에 보관 중일 수 있어요. 다시 연결되면 자동으로 올라와요 (상태·자세는 버려짐).",
            delayedCount: delayed.length};
  return {state: "synced", title: "동기화 정상",
          detail: delayed.length ? `최근 24시간에 늦게 도착한 알람 ${delayed.length}건 (로봇 오프라인 중 발생)` : "로봇 데이터가 바로 들어오고 있어요.",
          delayedCount: delayed.length};
}

// ── 복약 ──
export const hm = t => (t || "").slice(0, 5);   // "08:00:00" → "08:00"
const sameLocalDay = (a, b) => a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();

/** 오늘 복약 일정 + 기록(medication_logs) → 줄마다 상태. 기록이 없으면 지어내지 않음 */
export function medicationToday(schedule, logs, now = new Date()){
  const today = (logs || []).filter(l => sameLocalDay(new Date(l.due_at), now));
  return [...(schedule || [])].sort((a, b) => hm(a.time_of_day).localeCompare(hm(b.time_of_day))).map(s => {
    const t = hm(s.time_of_day);
    const [h, m] = t.split(":").map(Number);
    const due = new Date(now); due.setHours(h, m, 0, 0);
    const log = today.find(l => l.schedule_id === s.id) ||
                today.find(l => { const d = new Date(l.due_at); return d.getHours() === h && d.getMinutes() === m; });
    let status;
    if (!s.enabled) status = "off";
    else if (log) status = log.status;                                   // pending | confirmed | missed
    else status = now < due ? "upcoming" : "nolog";
    return {id: s.id, time: t, name: s.name || "", enabled: s.enabled, status,
            confirmed_at: log?.confirmed_at || null, method: log?.method || null};
  });
}
export const DOSE_STATUS = {
  confirmed: ["done", "✓ 복용 확인"], pending: ["now", "⏰ 알림 중"], missed: ["miss", "✗ 미확인"],
  upcoming: ["later", "예정"], nolog: ["later", "기록 없음"], off: ["later", "알림 꺼짐"],
};

/** 복약 일정 입력 검증. 반환: 오류 문장 또는 null */
export function validateDose(row, schedule, editingId = null){
  const t = hm(row.time_of_day);
  if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(t)) return "시각을 HH:MM 형식으로 넣어 주세요";
  if ((row.name || "").length > LIMITS.DOSE_NAME_MAX) return `약 이름은 ${LIMITS.DOSE_NAME_MAX}자 이하로 적어 주세요`;
  if ((schedule || []).some(s => s.id !== editingId && hm(s.time_of_day) === t)) return `${t}에 이미 복약 알림이 있어요`;
  if (editingId == null && (schedule || []).length >= LIMITS.DOSES_MAX) return `복약 알림은 최대 ${LIMITS.DOSES_MAX}개예요`;
  return null;
}

// ── 리듬 큐잉 ──
export const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
export function validSetting(key, v){
  const r = {target_bpm: [LIMITS.BPM_MIN, LIMITS.BPM_MAX], follow_limit_cm: [LIMITS.FOLLOW_MIN, LIMITS.FOLLOW_MAX],
             target_db: [LIMITS.DB_MIN, LIMITS.DB_MAX]}[key];
  return !!r && Number.isInteger(v) && v >= r[0] && v <= r[1];
}

/** 원격 보행 시작 전 안전 조건 (정지는 항상 허용). 반환 null=가능, 문장=불가 이유.
 *  bpm은 보내지 않는 게 기본 (로봇의 고정 박자 사용). 값을 줄 때만 범위 검사 */
export function rhythmStartBlock(robot, bpm = null){
  if (bpm !== null && bpm !== undefined && (!Number.isInteger(bpm) || bpm < LIMITS.BPM_MIN || bpm > LIMITS.BPM_MAX))
    return `박자는 ${LIMITS.BPM_MIN}~${LIMITS.BPM_MAX}보/분만 보낼 수 있어요`;
  if (!robot.status || robot.online !== true) return "로봇이 연결돼 있지 않아요";
  if (robot.delayed) return "로봇 신호가 늦게 오고 있어요. 잠시 뒤 다시 시도하세요";
  const s = robot.status;
  if (!s.esp32_ok) return "MechDog 몸(ESP32)이 응답하지 않아요";
  if (s.robot_tipped) return "로봇이 넘어져 있어요. 먼저 세워 주세요";
  if (s.mode === "alarm" || s.mode === "medication") return "로봇이 경보·복약 알림 중이에요";
  if (s.mode === "voice") return "로봇이 발성 훈련 안내 중이에요";
  if (s.mode === "navigating") return "로봇이 이동 중이에요";
  if (has(s.dog_battery_pct) && s.dog_battery_pct < 20) return "MechDog 배터리가 20% 미만이에요";
  return null;
}
export const COMMAND_ERROR = {
  not_connected: "이 기능은 로봇 원격 명령이 아직 연동되지 않았어요. 로봇에서 \"출발\"·\"멈춰\" 음성으로 조작하세요.",
  robot_offline: "로봇이 오프라인이라 명령을 보내지 못했어요.",
  timeout: "로봇이 응답하지 않았어요 (시간 초과). 로봇 상태를 확인하세요.",
  rejected: "로봇이 명령을 거절했어요.",
  network: "인터넷 연결이 끊겨 명령을 보내지 못했어요.",
  busy: "로봇이 다른 동작(보행·복약 알림 등) 중이라 시작하지 않았어요.",
  duplicate: "같은 명령이 이미 처리 중이에요 (다른 보호자가 먼저 보냈을 수 있어요).",
  // ── 로봇 이동 (M6, robot_commands nav_go 결과 error) ──
  lost: "7분 동안 길(마커)을 찾지 못해 그 자리에 멈췄어요. 로봇을 옮기거나 다시 보내 주세요.",
  no_route: "로봇 집 지도에 없는 방이에요. 지도를 확인하세요.",
  no_map: "로봇에 집 지도가 없어요. 지도 파일을 확인하세요.",
  sleep_hours: "취침 시간에는 이동하지 않아요 (어두우면 길을 잘 못 봐요).",
  pi_low: "라즈베리파이 배터리가 부족해요. 충전한 뒤 보내 주세요.",
  tipped: "로봇이 넘어져 있어요. 먼저 세워 주세요.",
  camera: "로봇 카메라가 꺼져 있어 길을 볼 수 없어요.",
  esp32: "MechDog 몸(ESP32)이 응답하지 않아요.",
  interrupted: "다른 동작(경보·복약 알림·보행)이 시작돼 이동을 멈췄어요.",
  fall_alarm: "쓰러짐이 감지돼 이동을 멈췄어요. 알람을 먼저 확인하세요.",
  cancelled: "이동을 멈췄어요.",
  restarted: "로봇 앱이 다시 시작돼 이동이 끝났어요.",
  app_stopped: "로봇 앱이 꺼져 이동이 끝났어요.",
  stale: "로봇이 이동 결과를 알리지 못했어요 (꺼졌거나 다시 시작됨).",
  expired: "로봇이 명령을 가져가지 않았어요 (꺼져 있거나 인터넷 끊김).",
  forbidden: "권한이 없어요 (돌봄팀에 등록된 계정인지 확인하세요).",
  no_bpm: "로봇이 아직 목표 박자를 받지 못했어요. 잠시 뒤 다시 시도하세요.",
  no_sound: "로봇에 발성 안내 소리 파일(MP3 번호)이 아직 설정되지 않았어요.",
  "no mp3": "로봇 MP3 모듈이 인식되지 않아 발성 안내를 재생할 수 없어요. MP3 모듈 연결을 확인하세요.",   // ESP32 sound 거절 그대로
  stopped: "시작이 확인되기 전에 안내가 멈췄어요 (음성 \"멈춰\"·다른 동작 시작 등).",   // F4 첫 안내 응답 전에 멈춤
};

/** 로봇 이동(방으로 보내기) 시작 전 조건 (M6). null=가능. 로봇 쪽에서도 다시 확인한다 (지도·취침 시간·배터리) */
export function navStartBlock(robot, target){
  if (!target) return "갈 방을 고르세요";
  if (!robot.status || robot.online !== true) return "로봇이 연결돼 있지 않아요";
  if (robot.delayed) return "로봇 신호가 늦게 오고 있어요. 잠시 뒤 다시 시도하세요";
  const s = robot.status;
  if (!s.esp32_ok) return "MechDog 몸(ESP32)이 응답하지 않아요";
  if (s.robot_tipped) return "로봇이 넘어져 있어요. 먼저 세워 주세요";
  if (s.mode === "navigating") return "로봇이 이미 이동 중이에요";
  if (s.mode && !["idle"].includes(s.mode)) return `로봇이 지금 "${MODE_LABEL[s.mode] || s.mode}"이라 보낼 수 없어요`;
  if (has(s.dog_battery_pct) && s.dog_battery_pct < 20) return "MechDog 배터리가 20% 미만이에요";
  return null;
}

/** robot_commands 행 → 화면 문장 {text, cls, done}. rooms: [{key,label}] */
export function navResultView(cmd, rooms = []){
  if (!cmd) return {text: "-", cls: "info", done: true};
  const label = (rooms.find(r => r.key === cmd.target) || {}).label || cmd.target || "";
  if (cmd.kind === "nav_stop") return cmd.status === "done" ? {text: "✓ 로봇에 멈춤을 전달했어요.", cls: "ok", done: true}
    : cmd.status === "pending" || cmd.status === "sent" ? {text: "로봇에 멈춤을 보내는 중…", cls: "info", done: false}
    : {text: "✗ 멈춤 전달 실패 — " + (COMMAND_ERROR[cmd.error || cmd.status] || cmd.error || cmd.status), cls: "err", done: true};
  if (cmd.status === "pending") return {text: `"${label}"(으)로 보내는 중… (로봇이 가져가기를 기다림)`, cls: "info", done: false};
  if (cmd.status === "sent") return {text: `🧭 "${label}"(으)로 이동 중이에요.`, cls: "info", done: false};
  if (cmd.status === "done") return cmd.error === "cancelled" ? {text: `■ "${label}" 이동을 멈췄어요.`, cls: "info", done: true}
    : {text: `✓ "${label}"에 도착했어요.`, cls: "ok", done: true};
  const why = cmd.status === "expired" ? "expired" : cmd.error;
  return {text: `✗ "${label}" 이동 실패 — ` + (COMMAND_ERROR[why] || why || "알 수 없는 이유"), cls: "err", done: true};
}

/** 지난 이동 결과를 카드에 얼마나 보여 줄지 (끝난 시각부터). 도착·멈춤은 잠깐, 실패는 놓치지 않게 길게 */
export const NAV_RESULT_SHOW_MS = {ok: 60_000, err: 10 * 60_000};

/** 이동 카드에 이 명령 결과를 보여 줄지. 진행 중이면 항상, 끝났으면 NAV_RESULT_SHOW_MS 안이고
 *  보호자가 다음 이동을 준비하며 닫지 않았을 때만 (dismissedId = 닫은 명령 id). 2026-12-03: 도착 문구가 10분 내내 남던 것 */
export function navResultVisible(cmd, nowMs, dismissedId = null){
  if (!cmd) return false;
  if (cmd.status === "pending" || cmd.status === "sent") return true;
  if (dismissedId != null && cmd.id === dismissedId) return false;
  const at = Date.parse(cmd.finished_at || cmd.requested_at);
  if (!Number.isFinite(at)) return false;
  const ok = cmd.status === "done";              // 도착 또는 멈춤(cancelled)
  return nowMs - at < (ok ? NAV_RESULT_SHOW_MS.ok : NAV_RESULT_SHOW_MS.err);
}

/** F4 안내 원격 시작 전 조건. null=가능. 안내형은 마이크를 쓰지 않지만 MP3를 박자음과 같이 쓰므로 대기 중에만 */
export function voiceGuideStartBlock(robot){
  if (!robot.status || robot.online !== true || robot.delayed) return "로봇이 연결돼 있지 않아요";
  const s = robot.status;
  if (!s.esp32_ok) return "MechDog 몸(ESP32)이 응답하지 않아요";
  if (s.mode && !["idle", "charging"].includes(s.mode)) return `로봇이 지금 "${MODE_LABEL[s.mode] || s.mode}"이라 시작할 수 없어요`;
  return null;
}

// ── 7일 통계 (rpc daily_stats) → 화면 배열 ──
export function dailyView(stats){
  const days = stats?.days || [];
  const pick = f => days.map(f);
  return {
    days: pick(d => d.day),
    voiceDb: pick(d => d.voice?.peak_db ?? null), voiceTarget: pick(d => d.voice?.target_db ?? null),
    walkSessions: pick(d => d.gait?.sessions ?? 0), walkMinutes: pick(d => Number(d.gait?.minutes ?? 0)),
    walkBpm: pick(d => d.gait?.avg_bpm ?? null), restarts: pick(d => d.gait?.restart_count ?? 0),
    dosesScheduled: pick(d => d.medication?.scheduled ?? 0), dosesTaken: pick(d => d.medication?.confirmed ?? 0),
    speakerRate: pick(d => d.speaker?.success_rate_pct ?? null),
    registeredSpeakers: stats?.registered_speakers ?? null,
  };
}
export const anyValue = arr => arr.some(v => has(v) && v !== 0);

// ── 오류 → 사용자 문장 ──
export function errorMessage(err){
  const code = err?.code, msg = String(err?.message || err || "");
  if (/max 8/.test(msg)) return `복약 알림은 최대 ${LIMITS.DOSES_MAX}개예요`;
  if (/min 1/.test(msg)) return "복약 알림은 최소 1개는 있어야 해요";
  if (code === "PD_CONFLICT") return "다른 보호자가 방금 먼저 바꿨어요. 최신 값을 불러왔으니 확인한 뒤 다시 저장해 주세요";
  if (code === "23505") return "같은 시각의 복약 알림이 이미 있어요";
  if (code === "23514") return "허용 범위를 벗어난 값이에요";
  if (code === "42501" || /not allowed|permission denied/i.test(msg)) return "권한이 없어요 (돌봄팀에 등록된 계정인지 확인하세요)";
  if (code === "PGRST301" || /JWT|token/i.test(msg)) return "로그인이 만료됐어요. 다시 로그인해 주세요";
  if (err?.name === "NetworkError" || /fetch|network|Failed to fetch|timeout/i.test(msg)) return "인터넷 연결을 확인해 주세요";
  return msg || "알 수 없는 오류";
}
export const isNetworkError = err => err?.name === "NetworkError" || /Failed to fetch|NetworkError|network|timeout/i.test(String(err?.message || err || ""));

// ── 형식 ──
export function fmtDuration(msv){
  if (msv == null || msv < 0) return "-";
  const s = Math.round(msv / 1000);
  if (s < 60) return `${s}초`;
  if (s < 3600) return `${Math.floor(s / 60)}분 ${s % 60}초`;
  return `${Math.floor(s / 3600)}시간 ${Math.floor((s % 3600) / 60)}분`;
}
export const fmtAge = s => s == null ? "-" : s < 2 ? "방금" : s < 60 ? `${Math.round(s)}초 전` : s < 3600 ? `${Math.round(s / 60)}분 전` : `${Math.round(s / 3600)}시간 전`;

// ── 실시간 모니터링 어휘 (2026-12-01 대시보드 개편, redesign/DASHBOARD_REDESIGN_PLAN.md) ──
// 연결: 연결됨 / 응답 지연 / 연결 끊김 / 신호 없음(받은 적 없음) / 확인 불가(대시보드 인터넷 끊김)
// 데이터: 데이터 수신 중 / 수신 지연 / 데이터 수신 불가 / 확인 불가
// 동작: 작동 중 / 대기 중 / 충전 중 / 오류 발생 / 알 수 없음
// 받지 못한 값을 정상처럼 보이지 않게: 끊기면 동작·센서는 "알 수 없음"으로만 표시한다.

/** robotView 결과 → 연결 상태 한 줄. state: ok | warn | off | never | unknown */
export function linkView(view){
  if (view.online === null) return {state: "unknown", label: "확인 불가", data: "확인 불가", detail: "대시보드 인터넷 끊김"};
  if (!view.status) return {state: "never", label: "신호 없음", data: "데이터 수신 불가", detail: "로봇 신호를 받은 적 없음"};
  if (view.link === "offline") return {state: "off", label: "연결 끊김", data: "데이터 수신 불가", detail: `${LIMITS.OFFLINE_AFTER_S}초 넘게 신호 없음`};
  if (view.delayed) return {state: "warn", label: "응답 지연", data: "수신 지연", detail: `신호 ${Math.round(view.age_seconds)}초 지연`};
  return {state: "ok", label: "연결됨", data: "데이터 수신 중", detail: "2초마다 상태 수신"};
}

const ACTIVE_MODES = ["walking", "paused", "medication", "alarm", "voice", "approaching", "navigating"];
/** 로봇이 지금 무엇을 하는지. state: active | idle | charging | error | unknown */
export function activityView(view){
  const s = view.status;
  if (!s) return {state: "unknown", label: "알 수 없음", detail: "로봇 신호 없음"};
  if (view.online !== true) return {state: "unknown", label: "알 수 없음", detail: view.online === null ? "대시보드 인터넷 끊김" : "연결이 끊겨 지금 동작을 몰라요"};
  if (s.esp32_ok === false) return {state: "error", label: "오류 발생", detail: "MechDog 몸(ESP32) 응답 없음"};
  if (s.robot_tipped === true) return {state: "error", label: "오류 발생", detail: "로봇이 넘어짐"};
  if (s.mode === "idle") return {state: "idle", label: "대기 중", detail: "명령을 기다리는 중"};
  if (s.mode === "charging") return {state: "charging", label: "충전 중", detail: "외부 전원 감지"};
  if (ACTIVE_MODES.includes(s.mode)) return {state: "active", label: "작동 중", detail: MODE_LABEL[s.mode]};
  return {state: "unknown", label: "알 수 없음", detail: s.mode ? `처음 보는 모드 "${s.mode}"` : "모드 데이터 없음"};
}

/**
 * 센서·장치별 상태. robot_status에 있는 값만 판단하고, 보고 필드가 없는 장치는 "상태 보고 없음"으로 둔다 (추측 금지).
 * state: ok | warn | crit | off | none | unknown
 */
export function sensorRows(view){
  const s = view.status, fresh = !!s && view.online === true;
  const unk = view.online === null ? "확인 불가" : "알 수 없음 (연결 끊김)";
  const esp = fresh && s.esp32_ok === true;
  const row = (key, name, state, text) => ({key, name, state, text});
  const noReport = (key, name) => row(key, name, "none", "상태 보고 없음");
  if (!s) return [
    row("esp32", "MechDog 몸 (ESP32)", "none", "신호 없음"), row("imu", "기울기 센서 (IMU)", "none", "신호 없음"),
    row("tof", "뒤 거리 센서 (ToF)", "none", "신호 없음"), row("laser", "레이저", "none", "신호 없음"),
    row("temp", "라즈베리파이 온도", "none", "신호 없음"), noReport("camera", "카메라 (쓰러짐 감지)"), noReport("mic", "마이크 (음성 명령)"), noReport("sonar", "앞 초음파 (장애물)"),
  ];
  if (!fresh) return ["esp32:MechDog 몸 (ESP32)", "imu:기울기 센서 (IMU)", "tof:뒤 거리 센서 (ToF)", "laser:레이저", "temp:라즈베리파이 온도"]
    .map(t => { const [k, n] = t.split(":"); return row(k, n, "unknown", unk); })
    .concat([noReport("camera", "카메라 (쓰러짐 감지)"), noReport("mic", "마이크 (음성 명령)"), noReport("sonar", "앞 초음파 (장애물)")]);
  const walking = s.mode === "walking" || s.mode === "paused";
  return [
    row("esp32", "MechDog 몸 (ESP32)", s.esp32_ok ? "ok" : "crit", s.esp32_ok ? "응답 중" : "응답 없음"),
    row("imu", "기울기 센서 (IMU)", !esp ? "unknown" : s.robot_tipped === true ? "crit" : s.robot_tipped === false ? "ok" : "none",
        !esp ? "알 수 없음" : s.robot_tipped === true ? "넘어짐 감지" : s.robot_tipped === false ? "정상 자세" : "데이터 없음 (IMU 못 씀)"),
    row("tof", "뒤 거리 센서 (ToF)", !esp ? "unknown" : has(s.follow_distance_cm) ? "ok" : "none",
        !esp ? "알 수 없음" : has(s.follow_distance_cm) ? `${Math.round(s.follow_distance_cm)}cm 측정 중` : walking ? "값 없음 (사람 안 보임·센서 없음)" : "보행 중에만 측정"),
    row("laser", "레이저", !esp ? "unknown" : s.laser_on === true ? "ok" : s.laser_on === false ? "off" : "none",
        !esp ? "알 수 없음" : s.laser_on === true ? "켜짐 (바닥 박자)" : s.laser_on === false ? "꺼짐" : "데이터 없음"),
    row("temp", "라즈베리파이 온도", !has(s.pi_temp_c) ? "none" : s.pi_temp_c >= 80 ? "crit" : s.pi_temp_c >= 75 ? "warn" : "ok",
        has(s.pi_temp_c) ? `${Math.round(s.pi_temp_c)}°C${s.pi_temp_c >= 75 ? " 과열 주의" : ""}` : "데이터 없음"),
    noReport("camera", "카메라 (쓰러짐 감지)"), noReport("mic", "마이크 (음성 명령)"), noReport("sonar", "앞 초음파 (장애물)"),
  ];
}

/** 오늘 복약 줄(medicationToday) → 진행 요약. 꺼진 알림은 빼고 센다. 기록 없는 줄을 복용으로 세지 않는다 */
export function medProgress(rows){
  const on = (rows || []).filter(r => r.enabled);
  const n = st => on.filter(r => r.status === st).length;
  return {total: on.length, confirmed: n("confirmed"), missed: n("missed"), pending: n("pending"), upcoming: n("upcoming"), nolog: n("nolog")};
}

/** 지금 알리는 중인 복약, 없으면 오늘 남은 첫 복약. 반환 {kind: "now"|"next"|"done"|"none", time, name, minutes} */
export function nextDose(rows, now = new Date()){
  const on = (rows || []).filter(r => r.enabled);
  if (!on.length) return {kind: "none"};
  const pend = on.find(r => r.status === "pending");
  if (pend) return {kind: "now", time: pend.time, name: pend.name, minutes: 0};
  const up = on.find(r => r.status === "upcoming");
  if (!up) return {kind: "done"};
  const [h, m] = up.time.split(":").map(Number);
  const due = new Date(now); due.setHours(h, m, 0, 0);
  return {kind: "next", time: up.time, name: up.name, minutes: Math.max(0, Math.round((due - now) / 60000))};
}
export const fmtIn = min => min < 1 ? "곧" : min < 60 ? `${min}분 뒤` : `${Math.floor(min / 60)}시간${min % 60 ? ` ${min % 60}분` : ""} 뒤`;

/**
 * 기능별 구현·검증 상태 (화면의 "구현 상태" 표시의 단일 기준). 완성되지 않은 것을 완성처럼 보이지 않게.
 * level: verified (실기기 확인) | built (구현, 실기기 통합 확인 전) | partial (일부만) | pending (팀 결정·연동 대기)
 * 근거 문서를 바꾸면 여기도 고친다.
 */
export const FEATURES = {
  fall:     {name: "쓰러짐 감지", level: "built",    note: "Pi 비전 구현 · 대시보드 연동 실기기 확인 전",
             ref: "docs/features.md F6·F7"},
  sos:      {name: "위급 신고", level: "partial",  note: "터치 3초 실기기 확인 (11/29) · \"도와줘\" 두 번(D-022) 구현, 실기기 확인 전",
             ref: "docs/validation/2026-11-29-t4-t8-integration-validation.md T6"},
  med:      {name: "복약 알림", level: "verified", note: "알림 → 터치 확인 실기기 확인 (11/29)",
             ref: "docs/validation/2026-11-29-t4-t8-integration-validation.md T5"},
  rhythm:   {name: "리듬 보행 · 레이저", level: "built", note: "화면 버튼(robot_commands)·음성 \"출발\" 연결 · 실기기 확인 전",
             ref: "docs/features.md F3, D-023"},
  voice:    {name: "발성 훈련 안내", level: "pending", note: "원격 시작·멈춤 연결 · 안내 MP3 파일·번호 팀 확정 전",
             ref: "docs/decisions.md D-016"},
  obstacle: {name: "로봇 방으로 보내기", level: "built", note: "마커 길찾기·장애물 비켜 가기·방으로 보내기(M6) 구현 · 실기기 확인 전",
             ref: "docs/navigation.md, D-019"},
};
export const FEATURE_LEVEL = {
  verified: ["✓", "실기기 확인"], built: ["◐", "구현 · 실기기 확인 전"], partial: ["◐", "일부 실기기 확인"], pending: ["○", "팀 확정 대기"],
};

// ── 오늘 하루 타임라인 (0~24시): 오늘 발생한 알람 + 오늘 복약 일정. 기록에 있는 것만 점으로 찍는다 ──
const dayFrac = d => (d.getHours() * 60 + d.getMinutes() + d.getSeconds() / 60) / 1440;
export function timelineItems(events, medRows, now = new Date()){
  const items = [];
  for (const e of events || []){
    const d = new Date(e.created_at);
    if (!sameLocalDay(d, now)) continue;
    const k = kind(e.source);
    items.push({type: "alert", frac: dayFrac(d), level: e.level, icon: k.icon, source: e.source, open: e.status === "new",
                label: `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")} ${k.name}`});
  }
  for (const r of medRows || []){
    if (!r.enabled) continue;
    const [h, m] = r.time.split(":").map(Number);
    items.push({type: "dose", frac: (h * 60 + m) / 1440, status: r.status, label: `${r.time} ${r.name || "복약"} · ${(DOSE_STATUS[r.status] || ["", r.status])[1]}`});
  }
  return {items: items.sort((a, b) => a.frac - b.frac), now: dayFrac(now)};
}

/** 7일 막대: 보행 횟수, 복약 확인 비율. 복약 기록이 없는 날은 0%가 아니라 null (기록 없음) */
export function weekBars(daily){
  if (!daily) return {walk: [], med: []};
  return {
    walk: daily.days.map((d, i) => ({day: d, v: daily.walkSessions[i] ?? 0})),
    med: daily.days.map((d, i) => {
      const sch = daily.dosesScheduled[i] ?? 0, tk = daily.dosesTaken[i] ?? 0;
      return {day: d, taken: tk, scheduled: sch, ratio: sch > 0 ? Math.round(tk / sch * 100) : null};
    }),
  };
}
