// 실제 연동: Supabase (docs/api.md "대시보드 ← Supabase"). anon 키 + 로그인 세션만 사용 → RLS(care_team) 안에서 동작.
// service_role 키는 여기 절대 넣지 않는다 (CLAUDE.md).
import {createClient} from "https://cdn.jsdelivr.net/npm/@supabase/supabase-js@2.45.4/+esm";

const TIMEOUT_MS = 8000;
const POSE_TOPIC = "robot:pose", POSE_EVENT = "pose";   // 004_realtime_cron.sql, pi/app/config.py pose_topic

function fetchWithTimeout(url, opts = {}){
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), TIMEOUT_MS);
  if (opts.signal) opts.signal.addEventListener("abort", () => ctrl.abort());
  return fetch(url, {...opts, signal: ctrl.signal})
    .catch(e => { const err = new Error(e.name === "AbortError" ? "timeout" : "Failed to fetch"); err.name = "NetworkError"; throw err; })
    .finally(() => clearTimeout(timer));
}

/** 조건부 update 결과가 0행 = 그사이 다른 사용자가 바꿨거나 지웠음 */
function conflictIfEmpty(rows){
  if (rows && rows.length) return rows[0];
  throw Object.assign(new Error("changed by another user"), {code: "PD_CONFLICT"});
}

export class SupabaseStore {
  constructor(cfg){
    this.mode = "supabase";
    // 명령 통로 robot_commands (db 007): 로봇 이동(nav)·리듬 보행(rhythm)·F4 발성 안내(voice_guide)를 Pi가 처리
    this.capabilities = {demo: false, rhythmCommands: true, voiceGuideCommands: true, navCommands: true};
    this.sb = createClient(cfg.supabaseUrl, cfg.supabaseAnonKey, {
      auth: {persistSession: true, autoRefreshToken: true},
      global: {fetch: fetchWithTimeout},
    });
    this.lastOkAt = 0;
    this.online = true;
  }

  async _q(builder){
    let res;
    try{ res = await builder; }
    catch(e){ this.online = false; throw e; }
    if (res.error){
      if (/Failed to fetch|NetworkError|timeout/i.test(res.error.message || "")) this.online = false;
      throw res.error;
    }
    this.lastOkAt = Date.now(); this.online = true;
    return res.data;
  }

  // ── 로그인 (Supabase Auth, 공개 가입 끔 → 초대받은 계정만) ──
  async session(){ return (await this.sb.auth.getSession()).data.session; }
  async signIn(email, password){
    const {error} = await this.sb.auth.signInWithPassword({email, password});
    if (error) throw error;
  }
  async signOut(){ await this.sb.auth.signOut(); }
  async isCareTeam(){ return !!(await this._q(this.sb.rpc("is_care_team"))); }

  // ── 알람 ──
  async listAlerts(){
    const cols = "id,source,severity,confidence,occurred_at,received_at,last_seen_at,merged_count,acknowledged_at,ack_note";
    const [recent, open] = await Promise.all([
      this._q(this.sb.from("alerts").select(cols).order("occurred_at", {ascending: false}).limit(50)),
      this._q(this.sb.from("alerts").select(cols).is("acknowledged_at", null).order("occurred_at", {ascending: false}).limit(200)),
    ]);
    return [...recent, ...open];
  }
  async alertsSince(sinceIso){
    return this._q(this.sb.from("alerts")
      .select("id,source,severity,confidence,occurred_at,received_at,merged_count,acknowledged_at,ack_note")
      .gte("occurred_at", sinceIso).order("occurred_at", {ascending: false}).limit(1000));
  }
  async ackAlert(id, note){
    return this._q(this.sb.rpc("ack_alert", {p_alert_id: id, p_note: note || null}));
  }
  /** Realtime postgres_changes (INSERT·UPDATE). 끊겨도 화면은 5초 확인 조회로 보완 */
  onAlertsChange(cb, onStatus = () => {}){
    const ch = this.sb.channel("alerts-changes")
      .on("postgres_changes", {event: "*", schema: "public", table: "alerts"}, p => p.new && cb(p.new))
      .subscribe(status => onStatus(status));
    return () => this.sb.removeChannel(ch);
  }

  // ── 로봇 상태 ──
  async robotLatest(){ return this._q(this.sb.from("robot_latest").select("*").maybeSingle()); }
  async followHistory(sinceMs){
    return this._q(this.sb.from("robot_status").select("received_at,follow_distance_cm")
      .gt("received_at", new Date(sinceMs).toISOString()).order("received_at", {ascending: true}).limit(60));
  }

  // ── 설정 (settings 단일 행, 컬럼 단위 권한: target_bpm·target_db·follow_limit_cm) ──
  async getSettings(){
    return this._q(this.sb.from("settings").select("target_bpm,target_db,follow_limit_cm,watch_after_arrival,updated_at").eq("id", 1).single());
  }
  /** expectedUpdatedAt: 화면이 불러온 updated_at. 그사이 다른 보호자가 저장했으면 덮어쓰지 않고 PD_CONFLICT (다중 사용자) */
  async updateSettings(patch, expectedUpdatedAt){
    let qb = this.sb.from("settings").update(patch).eq("id", 1);
    if (expectedUpdatedAt !== undefined) qb = expectedUpdatedAt === null ? qb.is("updated_at", null) : qb.eq("updated_at", expectedUpdatedAt);
    return conflictIfEmpty(await this._q(qb.select("target_bpm,target_db,follow_limit_cm,watch_after_arrival,updated_at")));
  }

  // ── 복약 일정 (medication_schedule: time_of_day·name·enabled, 1~8개는 DB가 막음) ──
  async listSchedule(){
    return this._q(this.sb.from("medication_schedule").select("id,time_of_day,name,enabled,updated_at").order("time_of_day"));
  }
  async addSchedule(row){
    return this._q(this.sb.from("medication_schedule").insert(row).select("id,time_of_day,name,enabled,updated_at").single());
  }
  async updateSchedule(id, patch, expectedUpdatedAt){
    let qb = this.sb.from("medication_schedule").update(patch).eq("id", id);
    if (expectedUpdatedAt !== undefined) qb = expectedUpdatedAt === null ? qb.is("updated_at", null) : qb.eq("updated_at", expectedUpdatedAt);
    return conflictIfEmpty(await this._q(qb.select("id,time_of_day,name,enabled,updated_at")));
  }
  async deleteSchedule(id){ return this._q(this.sb.from("medication_schedule").delete().eq("id", id)); }
  async medicationLogs(sinceIso){
    return this._q(this.sb.from("medication_logs").select("id,schedule_id,due_at,status,confirmed_at,method")
      .gte("due_at", sinceIso).order("due_at", {ascending: false}).limit(500));
  }

  // ── 7일 통계 ──
  async dailyStats(days = 7){ return this._q(this.sb.rpc("daily_stats", {p_days: days})); }

  // ── 자세 (Realtime Broadcast, private). 자세 보기를 열었을 때만 구독 → 닫으면 채널 제거 ──
  subscribePose({onPose, onState}){
    let ch = null, closed = false;
    (async () => {
      const s = await this.session();
      if (s) this.sb.realtime.setAuth(s.access_token);   // private 채널은 로그인 토큰 필요 (004 정책: care_team만)
      if (closed) return;
      ch = this.sb.channel(POSE_TOPIC, {config: {private: true}})
        .on("broadcast", {event: POSE_EVENT}, m => onPose(m.payload))
        .subscribe((status, err) => onState(status, err));
    })().catch(e => onState("CHANNEL_ERROR", e));
    return {close: () => { closed = true; if (ch) this.sb.removeChannel(ch); }};
  }

  // ── 로봇 이동 (M6, db 007 robot_commands·robot_rooms) ──
  /** 로봇 지도의 방 이름 목록 [{key, label}] (Pi가 시작할 때 올림. 마커 번호·지도 구조는 없음) */
  async listRooms(){ return this._q(this.sb.from("robot_rooms").select("key,label").order("sort")); }
  async navCommand(id){
    return this._q(this.sb.from("robot_commands").select("id,kind,target,status,error,requested_at,finished_at")
      .eq("id", id).maybeSingle());
  }
  /** 가장 최근 이동 명령 (다른 보호자가 보낸 것도 보이게) */
  async latestNavCommand(){
    return this._q(this.sb.from("robot_commands").select("id,kind,target,status,error,requested_at,finished_at")
      .eq("kind", "nav_go").order("requested_at", {ascending: false}).limit(1).maybeSingle());
  }
  /** cmd: "go" | "stop". 로봇이 가져갈 때까지(최대 약 15초) 기다린다. 반환 {ok, id?, error?, row?} */
  async sendNavCommand(cmd, {target = null} = {}){
    const kind = cmd === "go" ? "nav_go" : cmd === "stop" ? "nav_stop" : null;
    if (!kind) return {ok: false, error: "rejected"};
    return this._requestCommand(kind, target, row => row.status !== "pending");   // 이동은 sent(시작)면 성공
  }
  /** rpc request_robot_command → 행 상태를 1초마다 확인. doneWhen(row)이면 끝. 반환 {ok, id?, error?, row?} */
  async _requestCommand(kind, target, doneWhen){
    let id;
    try{ id = await this._q(this.sb.rpc("request_robot_command", {p_kind: kind, p_target: target})); }
    catch(e){
      const m = String(e?.message || "");
      if (/busy/.test(m)) return {ok: false, error: "duplicate"};
      if (/forbidden|permission/i.test(m)) return {ok: false, error: "forbidden"};
      if (/bad_/.test(m)) return {ok: false, error: "rejected"};
      return {ok: false, error: /fetch|network|timeout/i.test(m) ? "network" : "rejected"};
    }
    for (let i = 0; i < 20; i++){
      await new Promise(r => setTimeout(r, 1000));
      let row;
      try{ row = await this.navCommand(id); }catch(e){ continue; }
      if (!row || !doneWhen(row)) continue;
      if (row.status === "expired") return {ok: false, id, error: "expired", row};
      if (row.status === "failed") return {ok: false, id, error: row.error || "rejected", row};
      return {ok: true, id, row};                    // sent(이동 시작) 또는 done
    }
    return {ok: false, id, error: "timeout"};
  }

  // ── 리듬 큐잉 원격 명령 (robot_commands rhythm_*): 박자는 로봇이 설정 target_bpm을 씀 (bpm 인자는 보내지 않음) ──
  /** ESP32가 받았는지(done/failed)까지 기다린다 (Pi 2초 조회 + ESP32 응답, 보통 2~4초) */
  async sendRhythmCommand(cmd){
    const kind = cmd === "start" ? "rhythm_start" : cmd === "stop" ? "rhythm_stop" : null;
    if (!kind) return {ok: false, error: "rejected"};
    return this._requestCommand(kind, null, row => ["done", "failed", "expired"].includes(row.status));
  }
  /** F4 발성 안내 시작·멈춤 (robot_commands voice_guide_*). 시작은 첫 안내의 ESP32 응답으로 done (안내는 몇 분),
   *  못 하면 failed + 이유 (no_sound·esp32·busy, ESP32 거절 "no mp3" 등, 3초 응답 없음 timeout, 응답 전 멈춤 stopped) */
  async sendVoiceGuideCommand(cmd){
    const kind = cmd === "start" ? "voice_guide_start" : cmd === "stop" ? "voice_guide_stop" : null;
    if (!kind) return {ok: false, error: "rejected"};
    return this._requestCommand(kind, null, row => ["done", "failed", "expired"].includes(row.status));
  }
}
