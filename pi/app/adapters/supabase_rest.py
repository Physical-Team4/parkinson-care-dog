"""Supabase REST 연결 (PostgREST + Realtime Broadcast REST). 업무 판단 없음.

- service_role(secret) 키를 쓰므로 RLS를 우회한다 → Pi의 .env에만 두고 로그에 출력 금지.
- 새 형식 키(sb_secret_...)는 apikey 헤더만, 예전 JWT 키(eyJ...)는 Authorization도 함께 보낸다.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import requests

from pi.app.adapters.base import RemoteError
from pi.app.views.api_schemas import Op


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class SupabaseRest:
    def __init__(self, url: str, service_key: str, timeout_s: float = 3.0) -> None:
        self._base = url.rstrip("/")
        self._s = requests.Session()
        self._s.headers["apikey"] = service_key
        if service_key.startswith("eyJ"):
            self._s.headers["Authorization"] = f"Bearer {service_key}"
        self._timeout = timeout_s

    def _call(self, method: str, path: str, **kw: Any) -> requests.Response:
        try:
            resp = self._s.request(method, self._base + path, timeout=self._timeout, **kw)
        except requests.RequestException as e:  # 네트워크 끊김 → 재시도 대상
            raise RemoteError(type(e).__name__, permanent=False) from None
        if resp.status_code >= 400:
            # 4xx(429 제외)는 요청 자체가 잘못됨 → 재시도해도 실패
            permanent = 400 <= resp.status_code < 500 and resp.status_code not in (408, 429)
            raise RemoteError(f"HTTP {resp.status_code}: {resp.text[:200]}", permanent=permanent)
        return resp

    def execute(self, op: Op) -> Any:
        if op.kind == "rpc":
            return self._call("POST", f"/rest/v1/rpc/{op.target}", json=op.payload).json()
        if op.kind in ("insert", "upsert"):
            resolution = "ignore-duplicates" if op.kind == "insert" else "merge-duplicates"
            params = {"on_conflict": op.on_conflict} if op.on_conflict else None
            headers = {"Prefer": f"resolution={resolution},return=minimal"}
            self._call("POST", f"/rest/v1/{op.target}", json=op.payload, params=params, headers=headers)
            return None
        raise ValueError(f"unknown op kind: {op.kind}")

    def insert_status(self, row: dict) -> None:
        self._call("POST", "/rest/v1/robot_status", json=row, headers={"Prefer": "return=minimal"})

    def broadcast(self, topic: str, event: str, payload: dict) -> None:
        body = {"messages": [{"topic": topic, "event": event, "payload": payload, "private": True}]}
        self._call("POST", "/realtime/v1/api/broadcast", json=body)

    # ── 대시보드 명령 (db 007, M6) ──
    def claim_commands(self, kinds: list[str]) -> list[dict]:
        """pending 명령을 sent로 바꾸며 가져온다 (만료 정리 포함). 반환: robot_commands 행 목록."""
        return self._call("POST", "/rest/v1/rpc/claim_robot_commands", json={"p_kinds": kinds}).json() or []

    def finish_command(self, cmd_id: int, status: str, error: str | None = None) -> None:
        self._call("PATCH", "/rest/v1/robot_commands", params={"id": f"eq.{cmd_id}"},
                   json={"status": status, "error": error, "finished_at": _now_iso()},
                   headers={"Prefer": "return=minimal"})

    def fail_open_commands(self, kinds: list[str], error: str) -> None:
        """Pi 시작 시: 예전 실행에서 sent로 남은 명령을 실패로 닫는다 (재부팅 등)."""
        self._call("PATCH", "/rest/v1/robot_commands",
                   params={"status": "eq.sent", "kind": f"in.({','.join(kinds)})"},
                   json={"status": "failed", "error": error, "finished_at": _now_iso()},
                   headers={"Prefer": "return=minimal"})

    def set_rooms(self, rooms: list[dict]) -> None:
        """방 이름 목록 통째로 바꿈 ([{key, label}], 지도 구조는 보내지 않음)."""
        self._call("POST", "/rest/v1/rpc/set_robot_rooms", json={"p_rooms": rooms})

    def fetch_settings(self) -> dict:
        # 열 전체: 새 설정 열(008 watch_after_arrival 등)이 아직 없는 DB에서도 실패하지 않게
        s = self._call("GET", "/rest/v1/settings", params={"select": "*", "id": "eq.1"}).json()
        times = self._call("GET", "/rest/v1/medication_schedule",
                           params={"select": "time_of_day", "enabled": "eq.true",
                                   "order": "time_of_day"}).json()
        out = s[0] if s else {}
        out["medication_times"] = [t["time_of_day"][:5] for t in times]  # "08:00:00" → "08:00"
        return out
