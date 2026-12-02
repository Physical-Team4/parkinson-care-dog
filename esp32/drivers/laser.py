# 레이저 모듈 KY-008 (담당: C). ESP32 내부 포트 IO23 (decisions D-002 방법 4).
# 안전: 기본 꺼짐, 바닥만 향하게 장착. pin이 None이면 아무 동작 안 함.
# 보드 펌웨어도 IO23을 자기 출력에 연결해 레이저가 저절로 켜지거나 깜빡인 적이 있다 (mainboard.py v4 실기기).
#   → 쓸 때마다 Pin.init으로 핀을 GPIO 출력으로 되찾고, guard()로 꺼진 상태를 주기적으로 다시 건다.
# 배선: S → IO23, − → GND. 가운데(VCC) 핀은 연결하지 않는다 (연결하면 S와 상관없이 계속 켜질 수 있음, 2026-12-02 검증 기록 4-6).
from machine import Pin


class Laser:
    def __init__(self, pin_no):
        self._pin = Pin(pin_no, Pin.OUT, value=0) if pin_no is not None else None
        self._on = False

    def _write(self, v):
        try:
            self._pin.init(Pin.OUT, value=v)   # 펌웨어가 가져간 핀을 되찾으며 값 설정
        except Exception:
            self._pin.value(v)

    def on(self):
        if self._pin is not None:
            self._write(1)
            self._on = True

    def off(self):
        if self._pin is not None:
            self._write(0)
        self._on = False

    def guard(self):
        """꺼져 있어야 할 때 다시 끈다 (펌웨어가 핀을 건드려도 꺼진 상태 유지)."""
        if self._pin is not None and not self._on:
            self._write(0)

    def is_on(self):
        # 연결 안 됐으면 None (대시보드 laser_on=null)
        return self._on if self._pin is not None else None
