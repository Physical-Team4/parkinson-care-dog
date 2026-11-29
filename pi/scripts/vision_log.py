"""개발용 판정 기록 (담당 A): pose_viewer --log로 남긴 기록을 요약한다. 영상·사진은 기록하지 않는다.

    # Pi: 뷰어를 기록과 함께 켜기 (logs/는 .gitignore)
    python -m pi.scripts.pose_viewer --video --markers --log
      → 뷰어 터미널에 메모를 치고 Enter (예: "v3 바닥 눕기 시작") → 기록에 표시됨
    # Pi: 요약 출력 → 이 출력을 그대로 복사해 공유
    python -m pi.scripts.vision_log              # 가장 최근 기록
    python -m pi.scripts.vision_log logs/vision-20261129-153000.jsonl

기록 한 줄 = JSON 하나:
  {"t": 초, "at": "HH:MM:SS", "det": [[점수, x1, y1, x2, y2, 번호]], "focus": 번호, "states": {번호: [상태, 쉼]}}
      det 번호: 확정된 사람 번호, 0 = 아직 후보(가짜일 수 있음)
  {"t": 초, "at": ..., "alarm": {...}}     {"t": 초, "at": ..., "mark": "메모"}
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import threading
import time
from collections import Counter, defaultdict
from pathlib import Path

LOG_DIR = Path("logs")


class VisionLog:
    """pose_viewer Judge가 프레임마다 부른다. 파일은 줄 단위로 바로 쓴다 (꺼져도 남음)."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._f = path.open("a", encoding="utf-8")
        self._lock = threading.Lock()
        self._t0: float | None = None

    def _write(self, now_s: float, rec: dict) -> None:
        if self._t0 is None:
            self._t0 = now_s
        rec = {"t": round(now_s - self._t0, 2), "at": time.strftime("%H:%M:%S"), **rec}
        with self._lock:
            self._f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            self._f.flush()

    def frame(self, now_s: float, people, monitor) -> None:
        ids = {id(t.person): tid for tid, t in monitor.tracker.tracks.items() if t.seen_now}
        det = [[round(p.score, 3), *(round(v, 3) for v in p.bbox), ids.get(id(p), 0)] for p in people]
        focus = next((p.track_id for p in monitor.people if p.focus), None)
        states = {p.track_id: [p.state, p.resting] for p in monitor.people}
        self._write(now_s, {"det": det, "focus": focus, "states": states})

    def alarm(self, now_s: float, alarm: dict) -> None:
        self._write(now_s, {"alarm": alarm})

    def mark(self, now_s: float, text: str) -> None:
        self._write(now_s, {"mark": text})

    def close(self) -> None:
        with self._lock:
            self._f.close()


def new_log_path() -> Path:
    return LOG_DIR / time.strftime("vision-%Y%m%d-%H%M%S.jsonl")


def mark_console(vlog: VisionLog) -> None:
    """뷰어 터미널에서 메모 + Enter → 기록에 표시."""
    print("기록 중:", vlog.path, "— 메모를 치고 Enter (예: v3 바닥 눕기 시작)", flush=True)
    for line in sys.stdin:
        if text := line.strip():
            vlog.mark(time.perf_counter(), text)
            print(f"  ✔ 표시: {text}", flush=True)


# ── 요약 ──
def _q(xs: list[float]) -> str:
    if not xs:
        return "-"
    xs = sorted(xs)
    pick = lambda f: xs[min(len(xs) - 1, int(f * len(xs)))]  # noqa: E731
    return f"최소 {xs[0]:.2f} / 중간 {pick(0.5):.2f} / 최대 {xs[-1]:.2f}"


def _where(b: list[float]) -> str:
    cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    h = "왼쪽" if cx < 0.33 else "오른쪽" if cx > 0.67 else "가운데"
    v = "위" if cy < 0.33 else "아래" if cy > 0.67 else "중간"
    return f"{h}·{v} (중심 {cx:.2f},{cy:.2f} 크기 {b[2] - b[0]:.2f}x{b[3] - b[1]:.2f})"


def _motion(track: list[tuple[float, list[float]]]) -> str:
    """번호 하나의 박스 움직임 (키 = 박스 높이 중간값 대비). 옷·물건은 거의 0, 사람은 가만히 있어도 조금 움직인다."""
    if len(track) < 2:
        return "움직임 -"
    hs = sorted(b[3] - b[1] for _, b in track)
    h = max(hs[len(hs) // 2], 1e-6)
    cs = [((b[0] + b[2]) / 2, (b[1] + b[3]) / 2) for _, b in track]
    mx = sorted(c[0] for c in cs)[len(cs) // 2]
    my = sorted(c[1] for c in cs)[len(cs) // 2]
    spread = max(((x - mx) ** 2 + (y - my) ** 2) ** 0.5 for x, y in cs) / h
    steps, last = [], None                       # 1초 간격 이동
    for (t, _), c in zip(track, cs):
        if last is None or t - last[0] >= 1.0:
            if last is not None:
                steps.append(((c[0] - last[1][0]) ** 2 + (c[1] - last[1][1]) ** 2) ** 0.5 / h)
            last = (t, c)
    st = sorted(steps)
    step = f"1초 이동 중간 {st[len(st) // 2]:.3f}/최대 {st[-1]:.3f}" if st else "1초 이동 -"
    return f"움직임: 중심 최대 {spread:.3f}, {step}, 높이 변화 {(hs[-1] - hs[0]) / h:.3f}"


def _judgeable(r: dict) -> int:
    """이 프레임에서 자세 판정이 되는 사람 수 (monitor의 사람 수·F7 여러 명 멈춤과 같은 기준)."""
    return sum(1 for d in r["det"] if d[5] and (r["states"].get(str(d[5])) or ["none"])[0] != "none")


def _segments(lines: list[dict]) -> list[str]:
    """메모부터 다음 메모(또는 끝)까지 구간별: 판정 가능한 사람 수(F7과 같은 기준), 기준 사람의 자세 비율, 번호, 후보 수."""
    out, marks = [], [r for r in lines if "mark" in r]
    for i, m in enumerate(marks):
        end = marks[i + 1]["t"] if i + 1 < len(marks) else float("inf")
        fr = [r for r in lines if "det" in r and m["t"] <= r["t"] < end]
        if not fr:
            continue
        cnt = Counter(_judgeable(r) for r in fr)
        ids = sorted({d[5] for r in fr for d in r["det"] if d[5]})
        cand = sum(1 for r in fr for d in r["det"] if not d[5])
        out.append(f"  📝 {m['mark']} ({fr[0]['at']}~{fr[-1]['at']}, {fr[-1]['t'] - fr[0]['t']:.0f}초): 사람 수 "
                   + ", ".join(f"{k}명 {v * 100 / len(fr):.0f}%" for k, v in sorted(cnt.items()))
                   + f" / 보인 번호 {ids if ids else '없음'} / 후보 {cand}개")
        st = Counter((r["states"].get(str(r["focus"])) or ["없음"])[0] if r.get("focus") else "없음" for r in fr)
        out.append("      기준 사람 자세: " + ", ".join(f"{k} {v * 100 / len(fr):.0f}%" for k, v in st.most_common()))
    return out


def summarize(lines: list[dict]) -> str:
    frames = [r for r in lines if "det" in r]
    if not frames:
        return "프레임 기록 없음"
    out: list[str] = []
    dur = frames[-1]["t"] - frames[0]["t"]
    out.append(f"기록 {frames[0]['at']}~{frames[-1]['at']} ({dur:.0f}초), 프레임 {len(frames)}개, "
               f"평균 {len(frames) / max(dur, 1e-6):.1f} fps")

    # 확정된 사람별
    life: dict[int, dict] = {}
    for r in frames:
        for d in r["det"]:
            tid = d[5]
            if tid:
                e = life.setdefault(tid, {"first": r["at"], "t0": r["t"], "n": 0, "scores": [], "box": d[1:5],
                                          "states": Counter(), "track": []})
                e["track"].append((r["t"], d[1:5]))
                e["last"], e["t1"], e["n"] = r["at"], r["t"], e["n"] + 1
                e["scores"].append(d[0])
                e["states"][r["states"].get(str(tid), ["?"])[0]] += 1
    out.append(f"\n[확정된 사람] 번호 {len(life)}개 생김"
               + (f" (번호 {min(life)}~{max(life)})" if life else ""))
    for tid, e in sorted(life.items()):
        st = ", ".join(f"{k} {v}" for k, v in e["states"].most_common(3))
        out.append(f"  #{tid}: {e['first']}~{e['last']} ({e['t1'] - e['t0']:.0f}초, {e['n']}프레임) "
                   f"점수 {statistics.mean(e['scores']):.2f}, 처음 위치 {_where(e['box'])}, 상태 {st}")
        out.append(f"      {_motion(e['track'])}")
        if len(out) > 80:
            out.append("  ... (생략)")
            break

    # 사람 수
    cnt = Counter(sum(1 for d in r["det"] if d[5]) for r in frames)
    out.append("\n[화면의 확정된 사람 수] " + ", ".join(f"{k}명 {v * 100 / len(frames):.0f}%" for k, v in sorted(cnt.items())))
    flips = sum(1 for a, b in zip(frames, frames[1:])
                if sum(1 for d in a["det"] if d[5]) != sum(1 for d in b["det"] if d[5]))
    out.append(f"  사람 수가 바뀐 횟수 {flips}")
    jc = Counter(_judgeable(r) for r in frames)
    out.append("[판정 가능한 사람 수 (F7 기준)] " + ", ".join(f"{k}명 {v * 100 / len(frames):.0f}%" for k, v in sorted(jc.items())))

    # 후보 (확정 안 된 검출)
    cand = [(r, d) for r in frames for d in r["det"] if not d[5]]
    out.append(f"\n[후보 검출 (확정 전·가짜 가능)] {len(cand)}개, 점수 {_q([d[0] for _, d in cand])}")
    spots = Counter(_where(d[1:5]).split(" (")[0] for _, d in cand)
    if spots:
        out.append("  위치: " + ", ".join(f"{k} {v}" for k, v in spots.most_common(4)))
        for r, d in sorted(cand, key=lambda x: -x[1][0])[:3]:
            out.append(f"  점수 높은 예: {r['at']} 점수 {d[0]:.2f} {_where(d[1:5])}")
    real = [d[0] for r in frames for d in r["det"] if d[5]]
    out.append(f"  비교: 확정된 사람 점수 {_q(real)}")

    if seg := _segments(lines):
        out.append("\n[메모 구간별]")
        out.extend(seg)

    # 메모·알람 시간순
    ev = [r for r in lines if "mark" in r or "alarm" in r]
    out.append(f"\n[메모·알람] {sum('alarm' in r for r in ev)}개 알람")
    for r in ev:
        if "mark" in r:
            out.append(f"  {r['at']} 📝 {r['mark']}")
        else:
            a = r["alarm"]
            dt = a.get("detail", {})
            keep = {k: dt[k] for k in ("path", "track", "people", "lying_s", "torso_deg", "descent_ratio",
                                       "hip_drop", "from", "last_seen", "covered", "still_min", "posture") if k in dt}
            out.append(f"  {r['at']} 🚨 {a.get('source')} conf={round(a.get('confidence') or 0, 2)} {json.dumps(keep, ensure_ascii=False)}")
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("path", nargs="?", type=Path, help="기본: logs/ 안 가장 최근 vision-*.jsonl")
    args = ap.parse_args()
    path = args.path
    if path is None:
        logs = sorted(LOG_DIR.glob("vision-*.jsonl"))
        if not logs:
            raise SystemExit("logs/vision-*.jsonl 없음 (뷰어를 --log로 켜세요)")
        path = logs[-1]
    lines = []
    for ln in path.read_text(encoding="utf-8").splitlines():
        try:
            lines.append(json.loads(ln))
        except json.JSONDecodeError:
            pass                                    # 꺼지는 순간 잘린 줄
    print(f"== {path} ==")
    print(summarize(lines))


if __name__ == "__main__":
    main()
