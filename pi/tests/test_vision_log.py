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
