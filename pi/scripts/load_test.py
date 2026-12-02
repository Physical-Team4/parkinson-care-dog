"""Pi 동시 부하 시험 (담당 A, Phase 7 통합 전). 실제 앱처럼 비전 + 마커 + 음성 입력을 한꺼번에 돌리고 자원을 기록한다.

레포 루트, conda pd-dog 환경에서 (X1200 충전기를 뽑고 배터리로):
    python -m pi.scripts.load_test --minutes 20            # 비전(pose, Hailo) + 마커(매 프레임) + 마이크·VAD
    python -m pi.scripts.load_test --minutes 20 --asr      # + 발화마다 음성 인식 (.env STT_BACKEND, D-018: remote = PC)
    python -m pi.scripts.load_test --minutes 5 --no-voice  # 비전·마커만 (비교용)

- 비전: 카메라 → Hailo pose → ArUco 마커 인식을 매 프레임 (길찾기 + F6·F7이 같이 도는 경우와 같은 부하).
- 음성: 마이크 → Silero VAD (D-018: 인식은 PC에서 하므로 Pi에 남는 음성 부하). --asr면 발화를 인식기로도 보낸다.
- MechDog·Supabase는 쓰지 않는다. 프레임·음성은 메모리에서 처리 후 버린다 (저장·전송 없음).
- interval마다 한 줄: 비전 FPS, 발화 수, CPU(시스템·이 프로세스), 온도, throttled, X1200 잔량·전압.
  끝에 요약과 docs/home-test-checklist.md 6절에 붙일 줄.
"""
from __future__ import annotations

import argparse
import logging
import queue
import statistics
import threading
import time

from pi.app.config import load_settings
from pi.scripts.bench_pose import cpu_times, soc_temp_c, throttled

log = logging.getLogger("load_test")


class VoiceLoad:
    """마이크 → VAD (→ 인식) 스레드. 발화 수만 센다."""

    def __init__(self, s, asr: bool) -> None:
        from pi.app.adapters.microphone import UsbMicrophone
        from pi.app.adapters.silero_vad import SileroVadOnnx
        from pi.app.services.voice.vad import SpeechSegmenter, VadConfig
        self.mic = UsbMicrophone.from_settings(s)
        if self.mic is None:
            raise RuntimeError("MIC_DEVICE 미설정 (.env)")
        self.seg = SpeechSegmenter(SileroVadOnnx(s.vad_model_path), VadConfig.from_settings(s))
        self.cmd = None
        if asr:
            from pi.app.adapters.remote_stt import create_recognizer
            from pi.app.services.voice.commands import CommandRecognizer
            self.cmd = CommandRecognizer(create_recognizer(s))
        self.utterances = self.commands = self.errors = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="voice-load", daemon=True)

    def start(self) -> None:
        self.mic.start()
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                chunk = self.mic.read(timeout_s=0.2)
                if chunk is None:
                    continue
                for utt in self.seg.feed(chunk):
                    self.utterances += 1
                    if self.cmd is not None and self.cmd.handle(utt).event is not None:
                        self.commands += 1
            except Exception:  # noqa: BLE001 - 시험 중 오류는 세고 계속
                self.errors += 1
                log.exception("음성 루프 오류 (계속)")
                self._stop.wait(0.5)

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=3.0)
        self.mic.close()


def open_vision(s):
    from pi.app.adapters.camera import PiCamera
    from pi.app.adapters.hailo import HailoPoseEstimator
    from pi.app.adapters.markers import ArucoMarkerDetector
    from pi.app.controllers.vision_controller import VisionWorker, frame_interval_s
    if s.pose_hef is None:
        raise RuntimeError("POSE_HEF 미설정 (.env)")
    est = HailoPoseEstimator(s.pose_hef, s.pose_score_threshold, s.pose_iou_threshold, s.pose_max_people)
    cam = PiCamera((s.camera_width, s.camera_height), s.camera_hflip, s.camera_vflip)
    # 앱과 같은 FPS 제한 (.env VISION_MAX_FPS, 기본 20)
    return VisionWorker(cam, est, ArucoMarkerDetector(s.marker_dict), lambda: True,
                        min_interval_s=frame_interval_s(s.vision_max_fps))


def open_power(s):
    try:
        from pi.app.adapters.x1200 import X1200PowerMonitor
        return X1200PowerMonitor(s.x1200_i2c_bus, s.x1200_i2c_addr, s.x1200_pld_gpio, s.x1200_pld_power_ok_level)
    except Exception as e:  # noqa: BLE001
        log.warning("X1200 못 읽음 → 잔량 없이 진행: %s", e)
        return None


def fmt(v, spec: str, none: str = "-") -> str:
    return none if v is None else format(v, spec)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--minutes", type=float, default=20.0)
    ap.add_argument("--interval", type=float, default=30.0, help="기록 간격 (초)")
    ap.add_argument("--no-voice", action="store_true", help="마이크·VAD 끔")
    ap.add_argument("--asr", action="store_true", help="발화마다 음성 인식도 (.env STT_BACKEND)")
    ap.add_argument("--live", type=float, default=5.0,
                    help="이 초마다 인식 결과 한 줄 (사람 수·신뢰도·마커 번호). 0이면 끔")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    s = load_settings()

    # 음성을 먼저 연다: 설정 오류로 끝날 때 Hailo·카메라를 열어 둔 채 종료하면 Segmentation fault가 난다
    try:
        voice = None if args.no_voice else VoiceLoad(s, args.asr)
    except Exception as e:  # noqa: BLE001
        print(f"음성을 열 수 없음: {e}\n  → .env MIC_DEVICE·VAD_MODEL_PATH 확인 (docs/setup.md 2-7, 5), "
              "또는 --no-voice로 비전만 시험")
        return 2
    try:
        worker = open_vision(s)
    except Exception as e:  # noqa: BLE001
        print(f"비전을 열 수 없음: {e}")
        if voice is not None:
            voice.mic.close()
        return 2
    power = open_power(s)
    soc0 = power.battery_pct() if power else None
    v0 = power.battery_voltage() if power else None
    charging = power.charging() if power else None
    if charging:
        print("⚠ X1200 충전기가 연결됨 → 잔량 감소를 잴 수 없음. 뽑고 다시 시작하는 것을 권장")

    worker.start()
    if voice is not None:
        voice.start()
    t0 = last = time.monotonic()
    proc0 = last_proc = time.process_time()
    c0 = last_c = cpu_times()
    frames_last = people_frames = marker_frames = 0
    utt_last = 0
    seen_n = seen_people = 0                     # 이번 구간에 판정 큐에서 꺼낸 프레임 / 사람 보인 프레임
    seen_ids: set[int] = set()
    live_last, live_people, live_score, live_ids = time.monotonic(), 0, 0.0, set()
    fps_list: list[float] = []
    sys_list: list[float] = []
    temps: list[float] = []
    thr_seen: set[int] = set()
    print(f"시작: 비전(pose {s.pose_hef.name} + 마커 매 프레임)"
          f"{'' if voice is None else ' + 마이크·VAD' + (' + 인식(' + s.stt_backend + ')' if args.asr else '')}"
          f", {args.minutes:g}분, {args.interval:g}초마다 기록. Ctrl+C로 일찍 끝내도 요약 출력")
    print(f"시작 잔량 {fmt(soc0, '.1f')}% / {fmt(v0, '.2f')}V")
    print("  경과   비전FPS  발화  CPU시스템  CPU이프로세스  온도   throttled  잔량    전압   사람%  마커")
    if args.live:
        print(f"  (인식 확인: {args.live:g}초마다 '·' 줄 — 사람 수·신뢰도·마커 번호. 끄려면 --live 0)")
    try:
        while time.monotonic() - t0 < args.minutes * 60:
            try:
                fr = worker.results.get(timeout=0.5)
                people_frames += bool(fr.people)
                marker_frames += bool(fr.markers)
                seen_n += 1
                seen_people += bool(fr.people)
                ids = {m.marker_id for m in fr.markers or []}
                seen_ids |= ids
                live_ids |= ids
                if fr.people:
                    live_people = max(live_people, len(fr.people))
                    live_score = max(live_score, max(p.score for p in fr.people))
            except queue.Empty:
                pass
            if worker.error:
                print(f"비전 중단: {worker.error}")
                break
            now = time.monotonic()
            if args.live and now - live_last >= args.live:
                who = f"사람 {live_people}명 (신뢰도 최고 {live_score:.2f})" if live_people else "사람 없음"
                mk = f"마커 {sorted(live_ids)}" if live_ids else "마커 없음"
                print(f"    · {(now - t0) / 60:4.1f}분  {who}, {mk}"
                      + (f", 발화 누적 {voice.utterances}" if voice else ""), flush=True)
                live_last, live_people, live_score, live_ids = now, 0, 0.0, set()
            if now - last < args.interval:
                continue
            dt = now - last
            fps = (worker.frames - frames_last) / dt
            proc = (time.process_time() - last_proc) / dt * 100
            c = cpu_times()
            sys_cpu = (100 * (1 - (c[1] - last_c[1]) / max(1, c[0] - last_c[0]))) if c and last_c else None
            temp, thr = soc_temp_c(), throttled()
            soc = power.battery_pct() if power else None
            volt = power.battery_voltage() if power else None
            utt = voice.utterances if voice else 0
            fps_list.append(fps)
            if sys_cpu is not None:
                sys_list.append(sys_cpu)
            if temp is not None:
                temps.append(temp)
            if thr is not None:
                thr_seen.add(thr)
            print(f"  {(now - t0) / 60:5.1f}분  {fps:6.1f}  {utt - utt_last:4d}  {fmt(sys_cpu, '7.0f')}%  "
                  f"{proc:9.0f}%     {fmt(temp, '5.1f')}°C  {fmt(thr, '#x'):>8}  {fmt(soc, '5.1f')}%  {fmt(volt, '.2f')}V"
                  f"  {seen_people / max(seen_n, 1) * 100:4.0f}%  {sorted(seen_ids) or '-'}",
                  flush=True)
            seen_n = seen_people = 0
            seen_ids = set()
            last, last_proc, last_c, frames_last, utt_last = now, time.process_time(), c, worker.frames, utt
    except KeyboardInterrupt:
        print("Ctrl+C → 요약")
    finally:
        wall = time.monotonic() - t0
        proc_all = (time.process_time() - proc0) / max(wall, 1e-9) * 100
        c1 = cpu_times()
        sys_all = (100 * (1 - (c1[1] - c0[1]) / max(1, c1[0] - c0[0]))) if c0 and c1 else None
        soc1 = power.battery_pct() if power else None
        v1 = power.battery_voltage() if power else None
        frames = worker.frames
        worker.stop()
        if voice is not None:
            voice.stop()
        if power is not None:
            power.close()

    mins = wall / 60
    drop = (soc0 - soc1) if soc0 is not None and soc1 is not None else None
    per_h = drop / mins * 60 if drop is not None and mins > 0 else None
    thr_txt = ", ".join(f"{t:#x}" for t in sorted(thr_seen)) or "-"
    print(f"\n── 요약 ({mins:.1f}분)")
    print(f"비전: {frames}프레임, 평균 {frames / max(wall, 1e-9):.1f} FPS"
          f" (구간 최저 {min(fps_list):.1f})" if fps_list else f"비전: {frames}프레임")
    print(f"  사람 보인 프레임 {people_frames}, 마커 보인 프레임 {marker_frames} (판정 큐에서 꺼낸 것 기준)")
    if voice is not None:
        print(f"음성: 발화 {voice.utterances}개" + (f", 명령 {voice.commands}개" if args.asr else "")
              + f", 오류 {voice.errors}, 마이크 {voice.mic.stats()}")
    print(f"CPU: 시스템 평균 {fmt(sys_all, '.0f')}% (구간 최고 {fmt(max(sys_list) if sys_list else None, '.0f')}%), "
          f"이 프로세스 {proc_all:.0f}% (코어 1개 = 100%, 4코어 = 400%)")
    print(f"온도 최고 {fmt(max(temps) if temps else None, '.1f')}°C, throttled {thr_txt}")
    print(f"잔량 {fmt(soc0, '.1f')}% → {fmt(soc1, '.1f')}% ({fmt(drop, '.1f')}%p, 시간당 {fmt(per_h, '.1f')}%p), "
          f"전압 {fmt(v0, '.2f')}V → {fmt(v1, '.2f')}V" + (" (충전기 연결 상태)" if charging else ""))
    est = f"약 {100 / per_h:.1f}시간" if per_h else "-"
    print(f"100%에서 0%까지 이 부하로 {est} (선형 추정, 참고용)")
    print("\ndocs/home-test-checklist.md 6절에 붙일 줄:")
    print(f"- [x] 동시 부하 {mins:.0f}분 (pose+마커{'' if voice is None else '+VAD'}{'+인식' if args.asr else ''}): "
          f"FPS {frames / max(wall, 1e-9):.1f}, CPU sys {fmt(sys_all, '.0f')}%, 최고 {fmt(max(temps) if temps else None, '.0f')}°C, "
          f"throttled {thr_txt}, 잔량 {fmt(drop, '.1f')}%p / {mins:.0f}분")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
