# MechDog 보행 제어 (담당: C). Hiwonder 펌웨어 보행 API(HW_MechDog)를 감싼다.
# 박자에 맞춰 발이 닿도록 걸음 타이밍(set_gait_params)을 BPM에 맞춘다.
# 블로킹 대신 tick(now)에서 출발·자세 복귀를 처리한다.
import utime

import config
from controllers.serial_cmd import log


class Gait:
    def __init__(self):
        self._dog = None
        self._speed = 0
        self._driving = None          # 마지막 drive(보폭, 각도). 다른 동작(walk·stop) 뒤에는 None
        self._walk_at = None          # 걸음 설정 후 출발할 시각
        self._pose_at = None          # 정지 후 기본 자세로 돌아갈 시각
        self._tempo_set = False       # 리듬 보행이 걸음 타이밍을 바꿨는지 (이동 때 기본값으로 되돌림)
        try:
            from HW_MechDog import MechDog
            self._dog = MechDog()     # 생성 시 모터가 켜지며 기본 자세로 움직임
            self._dog.set_default_pose()
        except Exception as e:
            log("warn: MechDog init failed " + repr(e))

    def set_tempo(self, beat_ms):
        """걸음 1번 시간 = beat_ms × GAIT_STEP_BEAT_RATIO. 공중 시간은 고정, 나머지는 땅에 닿는 시간."""
        if self._dog is None:
            return
        step_ms = int(beat_ms * config.GAIT_STEP_BEAT_RATIO)
        touchdown_ms = step_ms - config.GAIT_LIFT_MS
        if touchdown_ms <= 0:
            log("warn: beat too short for GAIT_LIFT_MS")
            return
        self._dog.set_gait_params(config.GAIT_LIFT_MS, touchdown_ms, config.GAIT_LIFT_HEIGHT_MM)
        self._tempo_set = True

    def walk(self, speed):
        """걸음 설정이 적용될 시간을 두고 GAIT_START_DELAY_MS 뒤에 출발."""
        if self._dog is None:
            return
        self._speed = speed
        self._driving = None
        self._pose_at = None
        self._walk_at = utime.ticks_add(utime.ticks_ms(), config.GAIT_START_DELAY_MS)

    def drive(self, stride, angle):
        """로봇 이동(services/nav.py, A): 바로 move(보폭, 각도). 다음 drive·stop까지 계속 걷는다."""
        if self._dog is None:
            return
        self._walk_at = None
        self._pose_at = None
        if self._tempo_set:
            # 리듬 보행(예: 50 BPM)이 바꾼 느린 걸음 타이밍이 남아 있으면 이동이 느려지고 회전량이 달라진다
            # → 길찾기를 실측한 기본 타이밍으로 되돌린다 (A, 2026-12-03)
            self._dog.set_gait_params(*config.NAV_GAIT_PARAMS)
            self._tempo_set = False
            self._driving = None
        # 같은 값이면 다시 부르지 않는다: Pi가 0.2초마다 다시 보내는데 매번 move()를 부르면 걸음이 흔들렸다 (2026-11-30 A)
        if self._driving == (stride, angle):
            return
        self._driving = (stride, angle)
        self._dog.move(stride, angle)

    def stop(self):
        if self._dog is None:
            return
        self._walk_at = None
        self._driving = None
        self._dog.move(0, 0)
        self._pose_at = utime.ticks_add(utime.ticks_ms(), config.GAIT_STOP_POSE_DELAY_MS)

    def tick(self, now):
        if self._dog is None:
            return
        if self._walk_at is not None and utime.ticks_diff(now, self._walk_at) >= 0:
            self._walk_at = None
            self._dog.move(self._speed, 0)
        if self._pose_at is not None and utime.ticks_diff(now, self._pose_at) >= 0:
            self._pose_at = None
            self._dog.set_default_pose()
