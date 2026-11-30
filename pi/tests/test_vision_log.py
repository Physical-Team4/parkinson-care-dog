"""pose_viewer --log 기록·요약 (scripts/vision_log.py)."""
import json

from pi.scripts.pose_viewer import Judge
from pi.scripts.vision_log import VisionLog, summarize
from pi.tests.test_vision_rules import LIE, S_CONF, SETTLE, STAND, ghost, pose, timeline


def test_log_records_ids_candidates_alarm_and_summary(tmp_path):
    vlog = VisionLog(tmp_path / "logs" / "vision-test.jsonl")
    judge = Judge(S_CONF, vlog=vlog)
    vlog.mark(0.0, "v4 넘어짐")
    frames = timeline((SETTLE, STAND), (0.5, lambda t: [pose("lying", t)]), (6, LIE))
    for k, (now, people) in enumerate(frames):
        judge(people + ([ghost()] if k % 3 == 0 else []), now)
    vlog.close()

    lines = [json.loads(ln) for ln in vlog.path.read_text(encoding="utf-8").splitlines()]
    assert lines[0]["mark"] == "v4 넘어짐"
    dets = [d for r in lines if "det" in r for d in r["det"]]
    assert {d[5] for d in dets} == {0, 1}                    # 확정 1번 + 후보(0)
    assert [r["alarm"]["detail"]["path"] for r in lines if "alarm" in r] == ["descent"]
    assert "frame" not in lines[1] and "jpeg" not in lines[1]  # 영상 없음

    text = summarize(lines)
    assert "번호 1개 생김" in text and "#1:" in text
    assert "후보 검출" in text and "📝 v4 넘어짐" in text and "🚨 camera" in text


def test_summary_motion_and_segments(tmp_path):
    """옷(박스 고정)은 움직임 0, 가만히 앉은 사람(조금 흔들림)은 0보다 큼. 메모 구간별 사람 수."""
    import math

    from pi.tests.test_vision_rules import pose as P

    vlog = VisionLog(tmp_path / "v.jsonl")
    judge = Judge(S_CONF, vlog=vlog)
    vlog.mark(0.0, "빈 방")
    for now, _ in timeline((5, [None])):
        judge([P("standing", dx=0.3, dy=-0.1, score=0.7)], now)              # 옷: 그대로
    vlog.mark(5.0, "가만히 앉기")
    for now, _ in timeline((5, [None])):
        sway = 0.01 * math.sin(now * 3)
        judge([P("standing", dx=0.3, dy=-0.1, score=0.7), P("sitting", dx=-0.2 + sway, score=0.85)], 5.0 + now)
    vlog.close()

    text = summarize([json.loads(ln) for ln in vlog.path.read_text(encoding="utf-8").splitlines()])
    lines = text.splitlines()
    m1 = lines[next(i for i, ln in enumerate(lines) if ln.startswith("  #1:")) + 1]
    m2 = lines[next(i for i, ln in enumerate(lines) if ln.startswith("  #2:")) + 1]
    assert "중심 최대 0.000" in m1 and "중심 최대 0.000" not in m2
    assert "[메모 구간별]" in text
    seg = [ln for ln in lines if ln.startswith("  📝 가만히 앉기 (")]
    assert seg and "2명" in seg[0]
    i = lines.index(seg[0])
    assert lines[i + 1].startswith("      기준 사람 자세:")
    assert "[판정 가능한 사람 수 (F7 기준)]" in text
