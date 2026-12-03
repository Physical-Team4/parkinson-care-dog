// node --test dashboard/tests   (2026-12-01 개편: 실시간 모니터링 어휘·센서·복약 요약·기능 상태)
import test from "node:test";
import assert from "node:assert/strict";
import * as M from "../static/js/model.js";

const NOW = Date.parse("2026-12-01T03:00:00Z");
const st = (o = {}) => ({received_at: new Date(NOW - 2000).toISOString(), connected: true, age_seconds: 2, esp32_ok: true, mode: "idle",
  dog_battery_pct: 70, pi_battery_pct: 80, pi_temp_c: 55, follow_distance_cm: null, laser_on: false, robot_tipped: false, ...o});
const view = o => M.robotView(st(o), NOW);

test("linkView: 연결됨·응답 지연·끊김·신호 없음·확인 불가를 구분", () => {
  assert.deepEqual([M.linkView(view()).label, M.linkView(view()).data], ["연결됨", "데이터 수신 중"]);
  assert.equal(M.linkView(view({connected: false, age_seconds: 15})).label, "응답 지연");
  const off = M.linkView(view({connected: false, age_seconds: 45}));
  assert.deepEqual([off.state, off.label, off.data], ["off", "연결 끊김", "데이터 수신 불가"]);
  assert.equal(M.linkView(M.robotView(null, NOW)).label, "신호 없음");
  assert.equal(M.linkView(M.robotView(st(), NOW, false)).label, "확인 불가");
});

test("activityView: 작동 중·대기 중·충전 중·오류 발생, 끊기면 지금 동작을 지어내지 않음", () => {
  assert.equal(M.activityView(view()).label, "대기 중");
  const walk = M.activityView(view({mode: "walking"}));
  assert.deepEqual([walk.state, walk.label, walk.detail], ["active", "작동 중", "보행 훈련 중"]);
  assert.equal(M.activityView(view({mode: "charging", dog_battery_pct: null})).label, "충전 중");
  assert.equal(M.activityView(view({esp32_ok: false})).state, "error");
  assert.equal(M.activityView(view({robot_tipped: true})).detail, "로봇이 넘어짐");
  const lost = M.activityView(view({mode: "walking", connected: false, age_seconds: 60}));
  assert.deepEqual([lost.state, lost.label], ["unknown", "알 수 없음"]);
  assert.equal(M.activityView(view({mode: "dance"})).state, "unknown");
});

test("sensorRows: 보고 필드가 없는 카메라·마이크는 '상태 보고 없음', 끊기면 전부 '알 수 없음'", () => {
  const by = rows => Object.fromEntries(rows.map(r => [r.key, r]));
  const ok = by(M.sensorRows(view({mode: "walking", follow_distance_cm: 120.4})));
  assert.equal(ok.tof.text, "120cm 측정 중");
  assert.equal(ok.laser, undefined);   // 레이저는 하드웨어에서 뺌 (2026-12-03)
  assert.equal(ok.camera.text, "상태 보고 없음");
  assert.equal(ok.mic.state, "none");
  assert.equal(by(M.sensorRows(view())).tof.text, "보행 중에만 측정");
  assert.equal(by(M.sensorRows(view({robot_tipped: true}))).imu.state, "crit");
  assert.equal(by(M.sensorRows(view({pi_temp_c: 81}))).temp.state, "crit");
  const lost = M.sensorRows(view({connected: false, age_seconds: 60}));
  assert.ok(lost.filter(r => !["camera", "mic", "sonar"].includes(r.key)).every(r => r.state === "unknown"));
  assert.ok(M.sensorRows(M.robotView(null, NOW)).every(r => r.state === "none"));
  // ESP32 응답 없음이면 ESP32에서 오는 값(IMU·ToF)은 판단하지 않음
  assert.equal(by(M.sensorRows(view({esp32_ok: false, follow_distance_cm: 100}))).tof.state, "unknown");
});

test("medProgress·nextDose: 꺼진 알림 제외, 기록 없는 줄은 복용으로 세지 않음", () => {
  const rows = [
    {time: "08:00", name: "아침", enabled: true, status: "confirmed"},
    {time: "12:00", name: "점심", enabled: true, status: "nolog"},
    {time: "15:00", name: "간식", enabled: false, status: "off"},
    {time: "18:00", name: "저녁", enabled: true, status: "upcoming"},
    {time: "22:00", name: "자기 전", enabled: true, status: "upcoming"},
  ];
  assert.deepEqual(M.medProgress(rows), {total: 4, confirmed: 1, missed: 0, pending: 0, upcoming: 2, nolog: 1});
  const now = new Date(2026, 11, 1, 16, 30);
  assert.deepEqual(M.nextDose(rows, now), {kind: "next", time: "18:00", name: "저녁", minutes: 90});
  assert.equal(M.nextDose([{...rows[0], status: "pending"}], now).kind, "now");
  assert.equal(M.nextDose([rows[0]], now).kind, "done");
  assert.equal(M.nextDose([], now).kind, "none");
  assert.equal(M.fmtIn(90), "1시간 30분 뒤");
  assert.equal(M.fmtIn(120), "2시간 뒤");
  assert.equal(M.fmtIn(5), "5분 뒤");
});

test("FEATURES: 모든 기능에 알려진 구현 단계와 근거 문서가 있음", () => {
  for (const [k, f] of Object.entries(M.FEATURES)){
    assert.ok(M.FEATURE_LEVEL[f.level], k);
    assert.ok(f.ref && f.note, k);
  }
  assert.equal(M.FEATURES.med.level, "verified");          // T5 실기기 확인
  assert.notEqual(M.FEATURES.voice.level, "verified");     // 안내 음성 미확정
});

test("timelineItems: 오늘 알람·복약만, 시각 순서, 다른 날 알람은 빼기", () => {
  const now = new Date(2026, 11, 1, 15, 0);
  const iso = (h, m, day = 1) => new Date(2026, 11, day, h, m).toISOString();
  const ev = [
    {created_at: iso(14, 2), source: "camera", level: "crit", status: "new"},
    {created_at: iso(9, 30), source: "battery_low", level: "warn", status: "acknowledged"},
    {created_at: iso(23, 0, 30), source: "camera", level: "crit", status: "acknowledged"},   // 어제
  ];
  const rows = [{time: "08:00", name: "아침", enabled: true, status: "confirmed"}, {time: "12:00", name: "점심", enabled: false, status: "off"}];
  const t = M.timelineItems(ev, rows, now);
  assert.deepEqual(t.items.map(i => i.type), ["dose", "alert", "alert"]);
  assert.equal(t.items[2].label, "14:02 쓰러짐 감지 (넘어지는 동작)");
  assert.equal(t.items[2].open, true);
  assert.ok(Math.abs(t.now - 15 / 24) < 1e-9);
  assert.match(t.items[0].label, /복용 확인/);
});

test("weekBars: 복약 기록이 없는 날은 0%가 아니라 null", () => {
  const daily = {days: ["d1", "d2"], walkSessions: [2, 0], dosesScheduled: [0, 4], dosesTaken: [0, 3]};
  const w = M.weekBars(daily);
  assert.deepEqual(w.walk.map(x => x.v), [2, 0]);
  assert.deepEqual(w.med.map(x => x.ratio), [null, 75]);
  assert.deepEqual(M.weekBars(null), {walk: [], med: []});
});
