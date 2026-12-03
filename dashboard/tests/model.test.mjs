// node --test dashboard/tests   (Model: 순수 함수)
import test from "node:test";
import assert from "node:assert/strict";
import * as M from "../static/js/model.js";

const row = (o = {}) => ({id: 1, source: "camera", severity: "critical", confidence: 0.9, occurred_at: "2026-11-26T01:00:00Z",
  received_at: "2026-11-26T01:00:01Z", last_seen_at: "2026-11-26T01:00:00Z", merged_count: 1, acknowledged_at: null, ack_note: null, ...o});

test("toEvent: 팀 스키마 → 기존 화면 이름 (created_at·status·note)", () => {
  const e = M.toEvent(row({acknowledged_at: "2026-11-26T01:01:00Z", ack_note: "확인함"}));
  assert.equal(e.created_at, "2026-11-26T01:00:00Z");
  assert.equal(e.status, "acknowledged");
  assert.equal(e.note, "확인함");
  assert.equal(e.level, "crit");
  assert.equal(e.delayed_ms, 0);
});

test("toEvent: 등급은 severity 기준, 늦게 도착(대기열) 표시", () => {
  const e = M.toEvent(row({source: "battery_low", severity: "warning", received_at: "2026-11-26T01:10:00Z"}));
  assert.equal(e.level, "warn");
  assert.equal(e.delayed_ms, 10 * 60 * 1000);
});

test("mergeAlerts: 폴링·Realtime으로 같은 id가 와도 1건, 최신값으로 갱신", () => {
  const map = new Map();
  M.mergeAlerts(map, [row(), row({id: 2, occurred_at: "2026-11-26T02:00:00Z"})]);
  const out = M.mergeAlerts(map, [row({merged_count: 3}), row()]);
  assert.equal(out.length, 2);
  assert.equal(out[0].id, 2);                       // 최신순
  assert.equal(out.find(e => e.id === 1).merged_count, 1);   // 마지막으로 온 값
  const again = M.mergeAlerts(map, [row({acknowledged_at: "2026-11-26T03:00:00Z"})]);
  assert.equal(again.find(e => e.id === 1).status, "acknowledged");
});

test("alertsView: 50건 밖의 오래된 미확인 알람도 빠지지 않음", () => {
  const evs = Array.from({length: 60}, (_, i) => M.toEvent(row({id: i + 1, occurred_at: new Date(Date.UTC(2026, 10, 26, 0, 60 - i)).toISOString(),
    acknowledged_at: i === 59 ? null : "2026-11-26T05:00:00Z"})));
  const v = M.alertsView(evs);
  assert.equal(v.unacknowledged, 1);
  assert.ok(v.events.some(e => e.id === 60));
  assert.equal(v.events.length, 51);
});

test("robotView: 10초 안 연결 / 10~30초 응답 지연(끊김 아님) / 30초 넘으면 끊김, 조회 실패면 알 수 없음(null)", () => {
  const now = Date.parse("2026-11-26T01:00:05Z");
  const v = (r, ok) => M.robotView(r, now, ok);
  assert.equal(v({received_at: "2026-11-26T01:00:00Z", connected: true}).link, "online");
  // 2026-11-30: 서버가 connected=false(10초 넘음)여도 30초 전까지는 "응답 지연" → 끊김·재연결이 반복 표시되지 않게
  const late = v({received_at: "2026-11-26T00:59:45Z", connected: false});
  assert.deepEqual([late.link, late.online, late.delayed], ["delayed", true, true]);
  const gone = v({received_at: "2026-11-26T00:59:30Z", connected: false});
  assert.deepEqual([gone.link, gone.online], ["offline", false]);
  assert.equal(v(null).online, false);
  assert.equal(v({received_at: "2026-11-26T01:00:00Z"}, false).online, null);
  assert.equal(v({received_at: "2026-11-26T00:59:00Z"}).online, false);   // connected 없으면 이 PC 시계로
});

test("robotView: 서버 기준 age_seconds(db 006)를 쓰면 대시보드 PC 시계가 틀려도 정확", () => {
  const skewed = Date.parse("2026-11-26T01:01:00Z");      // PC 시계가 55초 빠름
  const r = {received_at: "2026-11-26T01:00:00Z", connected: true, age_seconds: 2.1};
  assert.equal(M.robotView(r, skewed).link, "online");
  assert.equal(M.robotView(r, skewed).age_seconds, 2.1);
  assert.equal(M.robotView({...r, connected: false, age_seconds: 12}, skewed).link, "delayed");
  assert.equal(M.robotView({...r, connected: false, age_seconds: 45}, skewed).link, "offline");
});

test("connectionRows: 안 보낸 값은 측정값처럼 보이지 않게 데이터 없음, 배터리와 충전은 따로", () => {
  const v = {status: {esp32_ok: true, mode: "walking", dog_battery_pct: null, pi_battery_pct: 55, pi_charging: null, received_at: "2026-11-26T01:00:00Z"}, online: true};
  const c = M.connectionRows(v);
  assert.equal(c.dogBattery[0], "none");
  assert.match(c.dogBattery[1], /측정 불가/);
  assert.deepEqual(c.piBattery.slice(0, 2), ["value", 55]);
  assert.equal(c.piCharging[0], "none");
  assert.equal(c.esp[0], "ok");
  assert.equal(c.dogCharging[0], "none");                   // 보행 중에는 ESP32가 충전 여부를 안 보냄 → 단정하지 않음
  assert.equal(c.last, null);
  // 로봇 충전 중: ESP32가 외부 전원을 감지하면 mode "charging" + 잔량 null
  const chg = M.connectionRows({...v, status: {...v.status, mode: "charging"}});
  assert.equal(chg.mode, "충전 중");
  assert.equal(chg.dogCharging[0], "on");
  assert.match(chg.dogBattery[1], /잔량 측정 불가/);
  assert.deepEqual(M.connectionRows({...v, status: {...v.status, mode: "charging", dog_battery_pct: 80}}).dogBattery.slice(0, 2), ["value", 80]);
  assert.equal(M.connectionRows({...v, status: {...v.status, mode: "idle", dog_battery_pct: 80}}).dogCharging[0], "off");   // 충전기 분리 → 해제
});

test("connectionRows: 배터리 전압을 못 재면(ADC 포화 등) 잔량·충전 모두 측정 불가, 충전 중으로 단정하지 않음", () => {
  const idle = {status: {esp32_ok: true, mode: "idle", dog_battery_pct: null, received_at: "2026-12-01T01:00:00Z"}, online: true};
  const c = M.connectionRows(idle);
  assert.deepEqual(c.dogBattery.slice(0, 2), ["none", "측정 불가 (배터리 전압을 읽지 못함)"]);
  assert.equal(c.dogCharging[0], "none");
  assert.match(c.dogCharging[1], /측정 불가/);
  assert.equal(M.connectionRows({...idle, status: {...idle.status, esp32_ok: false}}).dogBattery[1], "알 수 없음 (MechDog 응답 없음)");
});

test("connectionRows: 로봇 신호가 끊기면 '충전 중'·잔량을 지금 값처럼 유지하지 않음 (마지막 값은 따로)", () => {
  const s = {esp32_ok: true, mode: "charging", dog_battery_pct: 64, pi_battery_pct: 70, pi_charging: true, received_at: "2026-11-26T01:00:00Z"};
  for (const online of [false, null]){
    const off = M.connectionRows({status: s, online});
    assert.equal(off.esp[0], "unknown");
    assert.equal(off.mode, "-");
    assert.equal(off.dogCharging[0], "none");
    assert.equal(off.piCharging[0], "none");
    assert.equal(off.dogBattery[0], "none");
    assert.deepEqual(off.last, {dog: 64, pi: 70, at: s.received_at});
  }
  // ESP32만 응답 없음(Pi는 연결): MechDog 잔량·충전은 알 수 없음
  const noEsp = M.connectionRows({status: {...s, esp32_ok: false}, online: true});
  assert.equal(noEsp.dogBattery[0], "none");
  assert.equal(noEsp.dogCharging[0], "none");
  // 응답 지연 중에는 값은 보이되 지연 표시
  const late = M.connectionRows({status: {...s, mode: "idle"}, online: true, delayed: true, age_seconds: 14});
  assert.equal(late.pi[0], "warn");
  assert.match(late.dogBattery[2], /14초 지연/);
});

test("firstN: 최신순 5개만 보이고 나머지는 숨긴 개수로 (데이터는 그대로)", () => {
  const evs = Array.from({length: 12}, (_, i) => M.toEvent(row({id: i + 1, occurred_at: new Date(Date.UTC(2026, 10, 26, 0, i)).toISOString()})));
  const f = M.firstN(evs);
  assert.deepEqual(f.shown.map(e => e.id), [12, 11, 10, 9, 8]);
  assert.equal(f.hidden, 7);
  assert.equal(f.all.length, 12);
  assert.equal(evs.length, 12);
  assert.equal(M.firstN(evs.slice(0, 3)).hidden, 0);
  assert.equal(M.ALERTS_SHOWN, 5);
});

test("syncView: 대시보드 오프라인 / 로봇 오프라인 / 정상 + 지연 도착 건수", () => {
  const now = Date.parse("2026-11-26T02:00:00Z");
  const evs = [M.toEvent(row({received_at: "2026-11-26T01:30:00Z"}))];
  assert.equal(M.syncView({dashboardOnline: false, robot: {status: {}}, events: evs, nowMs: now}).state, "dashboard_offline");
  assert.equal(M.syncView({dashboardOnline: true, robot: {status: null}, events: [], nowMs: now}).state, "never");
  assert.equal(M.syncView({dashboardOnline: true, robot: {status: {}, online: false}, events: [], nowMs: now}).state, "robot_offline");
  const ok = M.syncView({dashboardOnline: true, robot: {status: {}, online: true}, events: evs, nowMs: now});
  assert.equal(ok.state, "synced");
  assert.equal(ok.delayedCount, 1);
});

test("medicationToday: 기록이 있으면 기록대로, 없으면 지어내지 않음", () => {
  const now = new Date(2026, 10, 26, 13, 0);
  const schedule = [{id: 1, time_of_day: "08:00:00", name: "아침 약", enabled: true},
                    {id: 2, time_of_day: "12:30:00", name: "점심 약", enabled: true},
                    {id: 3, time_of_day: "18:00:00", name: "저녁 약", enabled: true},
                    {id: 4, time_of_day: "22:00:00", name: "", enabled: false}];
  const logs = [{schedule_id: 1, due_at: new Date(2026, 10, 26, 8, 0).toISOString(), status: "confirmed", confirmed_at: new Date(2026, 10, 26, 8, 3).toISOString(), method: "touch"},
                {schedule_id: 1, due_at: new Date(2026, 10, 25, 8, 0).toISOString(), status: "missed"}];   // 어제 기록은 무시
  const r = M.medicationToday(schedule, logs, now);
  assert.deepEqual(r.map(x => x.status), ["confirmed", "nolog", "upcoming", "off"]);
  assert.equal(r[0].method, "touch");
});

test("validateDose: 형식·중복·이름 길이·최대 8개", () => {
  const sch = [{id: 1, time_of_day: "08:00:00"}];
  assert.equal(M.validateDose({time_of_day: "09:00", name: "약"}, sch), null);
  assert.match(M.validateDose({time_of_day: "08:00"}, sch), /이미/);
  assert.equal(M.validateDose({time_of_day: "08:00"}, sch, 1), null);          // 자기 자신은 중복 아님
  assert.match(M.validateDose({time_of_day: "25:00"}, sch), /HH:MM/);
  assert.match(M.validateDose({time_of_day: "09:00", name: "가".repeat(21)}, sch), /20자/);
  const full = Array.from({length: 8}, (_, i) => ({id: i, time_of_day: `0${i}:00:00`}));
  assert.match(M.validateDose({time_of_day: "09:00"}, full), /최대 8/);
});

test("rhythmStartBlock: 팀 안전 조건 (범위·연결·ESP32·넘어짐·배터리)", () => {
  const ok = {status: {esp32_ok: true, robot_tipped: false, mode: "idle", dog_battery_pct: 60}, online: true};
  assert.equal(M.rhythmStartBlock(ok, 96), null);
  assert.match(M.rhythmStartBlock(ok, 120), /50~110/);
  assert.match(M.rhythmStartBlock({...ok, online: false}, 96), /연결/);
  assert.match(M.rhythmStartBlock({...ok, status: {...ok.status, esp32_ok: false}}, 96), /ESP32/);
  assert.match(M.rhythmStartBlock({...ok, status: {...ok.status, robot_tipped: true}}, 96), /넘어져/);
  assert.match(M.rhythmStartBlock({...ok, status: {...ok.status, dog_battery_pct: 10}}, 96), /배터리/);
  assert.equal(M.rhythmStartBlock({...ok, status: {...ok.status, dog_battery_pct: null}}, 96), null);   // 미연동은 막지 않음
  // 2026-11-30: 박자는 로봇 고정값 → bpm 없이 보냄
  assert.equal(M.rhythmStartBlock(ok), null);
  assert.equal(M.rhythmStartBlock(ok, M.RHYTHM_FIXED_BPM), null);
  assert.match(M.rhythmStartBlock({...ok, delayed: true}), /늦게/);
  assert.match(M.rhythmStartBlock({...ok, status: {...ok.status, mode: "voice"}}), /발성/);
});

test("voiceGuideStartBlock: 대기·충전 중에만 F4 안내 시작", () => {
  const ok = {status: {esp32_ok: true, mode: "idle"}, online: true};
  assert.equal(M.voiceGuideStartBlock(ok), null);
  assert.equal(M.voiceGuideStartBlock({...ok, status: {...ok.status, mode: "charging"}}), null);
  assert.match(M.voiceGuideStartBlock({...ok, status: {...ok.status, mode: "walking"}}), /보행/);
  assert.match(M.voiceGuideStartBlock({...ok, online: false}), /연결/);
  assert.match(M.voiceGuideStartBlock({...ok, status: {...ok.status, esp32_ok: false}}), /ESP32/);
});

test("F4 설정: 안내형(D-016)이 기본, 보정 전 dB 표시 / 고정 BPM 50 (D-023)", () => {
  assert.equal(M.F4.mode, "guide");
  assert.equal(M.F4.calibrated, false);
  assert.equal(M.RHYTHM_FIXED_BPM, 50);
  assert.match(M.errorMessage({code: "PD_CONFLICT"}), /다른 보호자/);
});

test("validSetting: DB CHECK 범위와 같음", () => {
  assert.ok(M.validSetting("target_bpm", 50) && M.validSetting("target_bpm", 110));
  assert.ok(!M.validSetting("target_bpm", 49));
  assert.ok(!M.validSetting("target_bpm", 111) && !M.validSetting("target_bpm", 95.5));
  assert.ok(M.validSetting("follow_limit_cm", 300) && !M.validSetting("follow_limit_cm", 40));
  assert.ok(!M.validSetting("unknown", 1));
});

test("dailyView: daily_stats 형식(docs/api.md) → 배열, 없는 값은 null 유지", () => {
  const v = M.dailyView({registered_speakers: 2, days: [
    {day: "2026-11-25", medication: {scheduled: 4, confirmed: 3}, gait: {sessions: 0, minutes: 0, avg_bpm: null, restart_count: 0}, voice: {peak_db: null, target_db: null}, speaker: {success_rate_pct: null}},
    {day: "2026-11-26", medication: {scheduled: 4, confirmed: 4}, gait: {sessions: 2, minutes: 18.5, avg_bpm: 95.2, restart_count: 3}, voice: {peak_db: 71.4, target_db: 68}, speaker: {success_rate_pct: 92}}]});
  assert.deepEqual(v.voiceDb, [null, 71.4]);
  assert.deepEqual(v.walkMinutes, [0, 18.5]);
  assert.equal(v.registeredSpeakers, 2);
  assert.ok(M.anyValue(v.walkSessions));
  assert.ok(!M.anyValue([0, null]));
});

test("errorMessage: DB 오류 코드 → 쉬운 문장", () => {
  assert.match(M.errorMessage({code: "P0001", message: "medication schedule: max 8 times"}), /최대 8/);
  assert.match(M.errorMessage({code: "P0001", message: "medication schedule: min 1 time"}), /최소 1/);
  assert.match(M.errorMessage({code: "23505", message: "dup"}), /이미/);
  assert.match(M.errorMessage({code: "42501", message: "not allowed"}), /권한/);
  assert.match(M.errorMessage({name: "NetworkError", message: "Failed to fetch"}), /인터넷/);
  assert.ok(M.isNetworkError(new TypeError("Failed to fetch")));
});

test("navigating: 화면 이름 '이동 중', 이동 중에는 원격 보행 시작 막음", () => {
  assert.equal(M.MODE_LABEL.navigating, "이동 중");
  const robot = {status: {esp32_ok: true, mode: "navigating", robot_tipped: false}, online: true, delayed: false};
  assert.match(M.rhythmStartBlock(robot), /이동 중/);
});

test("로봇 이동 (M6): 시작 조건·결과 문장·길 잃음 알람 이름", () => {
  const live = st => ({status: {esp32_ok: true, mode: "idle", dog_battery_pct: 80, ...st}, online: true, delayed: false});
  assert.equal(M.navStartBlock(live(), ""), "갈 방을 고르세요");
  assert.equal(M.navStartBlock(live(), "bedroom"), null);
  assert.match(M.navStartBlock(live({mode: "walking"}), "bedroom"), /보행/);
  assert.match(M.navStartBlock(live({mode: "navigating"}), "bedroom"), /이미 이동/);
  assert.match(M.navStartBlock(live({robot_tipped: true}), "bedroom"), /넘어져/);
  assert.match(M.navStartBlock({status: null, online: false}, "bedroom"), /연결/);
  const rooms = [{key: "bedroom", label: "안방"}];
  const v = (o) => M.navResultView({id: 1, kind: "nav_go", target: "bedroom", status: "sent", error: null, ...o}, rooms);
  assert.match(v({}).text, /안방.*이동 중/);
  assert.equal(v({}).done, false);
  assert.match(v({status: "done"}).text, /도착/);
  assert.match(v({status: "done", error: "cancelled"}).text, /멈췄어요/);
  assert.match(v({status: "failed", error: "lost"}).text, /7분/);
  assert.match(v({status: "failed", error: "sleep_hours"}).text, /취침/);
  assert.match(v({status: "expired"}).text, /가져가지 않았어요/);
  assert.equal(M.kind("nav_lost").level, "warn");
  assert.match(M.kind("nav_lost").name, /길 잃음/);
});

test("navResultVisible: 도착·멈춤은 1분, 실패는 10분, 다음 이동을 준비하면 바로 내림 (2026-12-03 도착 문구가 계속 남음)", () => {
  const end = Date.parse("2026-12-03T08:59:34Z");
  const c = (o) => ({id: 17, kind: "nav_go", status: "done", error: null, requested_at: "2026-12-03T08:58:11Z", finished_at: "2026-12-03T08:59:34Z", ...o});
  assert.equal(M.navResultVisible(null, end), false);
  assert.equal(M.navResultVisible(c({status: "sent", finished_at: null}), end + 3600_000), true);   // 이동 중은 늘
  assert.equal(M.navResultVisible(c({}), end + 59_000), true);                                      // 도착 직후
  assert.equal(M.navResultVisible(c({}), end + 61_000), false);                                     // 1분 뒤 내림
  assert.equal(M.navResultVisible(c({error: "cancelled"}), end + 61_000), false);
  assert.equal(M.navResultVisible(c({status: "failed", error: "lost"}), end + 9 * 60_000), true);  // 실패는 놓치지 않게
  assert.equal(M.navResultVisible(c({status: "failed", error: "lost"}), end + 11 * 60_000), false);
  assert.equal(M.navResultVisible(c({status: "expired", finished_at: null}), Date.parse("2026-12-03T08:58:11Z") + 60_000), true);
  assert.equal(M.navResultVisible(c({}), end + 1000, 17), false);                                   // 보호자가 닫음
  assert.equal(M.navResultVisible(c({id: 18, status: "sent"}), end + 1000, 18), true);              // 진행 중은 닫혀도 보임
});

test("COMMAND_ERROR: F4 첫 안내를 ESP32가 거절(no mp3)·응답 없음(timeout)이면 이유를 문장으로", () => {
  assert.match(M.COMMAND_ERROR["no mp3"], /MP3 모듈/);
  assert.match(M.COMMAND_ERROR.timeout, /시간 초과/);
  assert.match(M.COMMAND_ERROR.stopped, /멈췄어요/);   // 첫 안내 응답 전에 멈춤
});
