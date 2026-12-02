# VL53L1X ToF 거리 센서 (담당: C). 뒤쪽, 주소 0x29. docs/mechdog-tof.md
# mainboard.py에서 실기기로 확인한 드라이버를 옮김 (ST ULD 기본 설정).
# - 보드의 포트 번호와 코드의 버스 번호가 다를 수 있어 TOF_I2C_BUS를 먼저, 없으면 다른 버스를 scan()으로 찾는다.
# - 블로킹 금지: update(now)는 새 측정이 있을 때만 읽는다 (센서가 연속 측정).
# - distance_cm(): 최근 TOF_MEDIAN_N개 중 절반 넘게 유효하면 중앙값(cm), 아니면 None.
# 센서를 못 찾으면 꺼진 채로 동작. 리듬 큐잉은 보행 시작 때 find()로 다시 찾고, 그래도 없으면 시작을 거부한다 (RHYTHM_REQUIRE_TOF).
import utime

import config
from controllers.serial_cmd import log

_DEFAULT_CONFIG = bytes([
    0x00, 0x00, 0x00, 0x01, 0x02, 0x00, 0x02, 0x08, 0x00, 0x08, 0x10, 0x01, 0x01, 0x00, 0x00, 0x00,
    0x00, 0xff, 0x00, 0x0F, 0x00, 0x00, 0x00, 0x00, 0x00, 0x20, 0x0b, 0x00, 0x00, 0x02, 0x0a, 0x21,
    0x00, 0x00, 0x05, 0x00, 0x00, 0x00, 0x00, 0xc8, 0x00, 0x00, 0x38, 0xff, 0x01, 0x00, 0x08, 0x00,
    0x00, 0x01, 0xcc, 0x0f, 0x01, 0xf1, 0x0d, 0x01, 0x68, 0x00, 0x80, 0x08, 0xb8, 0x00, 0x00, 0x00,
    0x00, 0x0f, 0x89, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x01, 0x0f, 0x0d, 0x0e, 0x0e, 0x00,
    0x00, 0x02, 0xc7, 0xff, 0x9B, 0x00, 0x00, 0x00, 0x01, 0x00, 0x00,
])   # 레지스터 0x2D ~ 0x87

NO_NEW = -1                   # read(): 아직 새 측정 없음


class VL53L1X:
    def __init__(self, i2c=None):
        """i2c를 주면 그 버스만 쓴다 (테스트용). 없으면 TOF_I2C_BUS → 다른 버스 순서로 찾는다."""
        self.enabled = False
        self.bus = None
        self._i2c = None
        self._mode = "mem16"
        self._hist = []
        self._last_new = None     # 마지막 새 측정 시각
        self._last_read = None
        self._given = i2c
        if not config.TOF_ENABLED and i2c is None:
            return
        self.find()

    def find(self):
        """센서를 찾아 연속 측정 시작. 찾으면 True. 부팅 때와, 못 찾았으면 보행 시작 때 다시 부른다
        (2026-12-02 검증 5-1: 부팅 때 가끔 못 찾음). 센서가 있으면 초기화에 최대 약 2초 걸린다."""
        if not config.TOF_ENABLED and self._given is None:
            return False
        self._hist, self._last_new, self._last_read = [], None, None
        for bus, dev in self._candidates(self._given):
            try:
                if config.TOF_ADDR not in dev.scan():
                    continue
                self._i2c = dev
                self._init()
                self.enabled, self.bus = True, bus
                log("tof ok bus " + str(bus) + " " + self._mode)
                return True
            except Exception as e:
                log("warn: tof init failed bus " + str(bus) + " " + repr(e))
        self._i2c = None
        self.enabled = False
        log("warn: no tof")
        return False

    def _candidates(self, i2c):
        if i2c is not None:
            yield None, i2c
            return
        try:
            import Hiwonder_IIC
        except Exception:
            return
        for bus in (config.TOF_I2C_BUS, 1, 2):
            if bus is None:
                continue
            try:
                yield bus, Hiwonder_IIC.IIC(bus)
            except Exception:
                pass

    # ── 레지스터 (16비트 주소). 펌웨어에 따라 writeto_mem(addrsize=16)이 안 되면 raw로 ──
    def _w(self, reg, data):
        if self._mode == "mem16":
            self._i2c.writeto_mem(config.TOF_ADDR, reg, data, addrsize=16)
        else:
            self._i2c.writeto(config.TOF_ADDR, bytes([reg >> 8, reg & 0xFF]) + data)

    def _r(self, reg, n):
        if self._mode == "mem16":
            return self._i2c.readfrom_mem(config.TOF_ADDR, reg, n, addrsize=16)
        self._i2c.writeto(config.TOF_ADDR, bytes([reg >> 8, reg & 0xFF]))
        return self._i2c.readfrom(config.TOF_ADDR, n)

    def _find_mode(self):
        for mode in ("mem16", "raw"):
            self._mode = mode
            try:
                idb = self._r(0x010F, 2)
                if idb[0] == 0xEA and idb[1] == 0xCC:   # 모델 ID
                    return True
            except Exception:
                pass
        return False

    def _init(self):
        """부팅 때 1번 (최대 약 2초 대기). 이후 연속 측정."""
        if not self._find_mode():
            raise OSError("model id not found")
        for _ in range(100):                  # 센서 부팅 대기
            if self._r(0x00E5, 1)[0] & 0x01:
                break
            utime.sleep_ms(10)
        self._w(0x002D, _DEFAULT_CONFIG)
        self._w(0x0087, bytes([0x40]))        # 첫 측정 시작
        for _ in range(100):
            if self._data_ready():
                break
            utime.sleep_ms(10)
        self._w(0x0086, bytes([0x01]))        # 인터럽트 지움
        self._w(0x0087, bytes([0x00]))        # 측정 멈춤
        self._w(0x0008, bytes([0x09]))
        self._w(0x000B, bytes([0x00]))
        self._w(0x0087, bytes([0x40]))        # 연속 측정 시작

    def _data_ready(self):
        pol = 0 if (self._r(0x0030, 1)[0] & 0x10) else 1
        return (self._r(0x0031, 1)[0] & 0x01) == pol

    def read(self):
        """mm, None(대상 없음·무효), NO_NEW(새 측정 없음)."""
        if not self._data_ready():
            return NO_NEW
        status = self._r(0x0089, 1)[0] & 0x1F
        d = self._r(0x0096, 2)
        mm = (d[0] << 8) | d[1]
        self._w(0x0086, bytes([0x01]))        # 다음 측정을 위해 인터럽트 지움
        if status != 9 or mm == 0:            # 9 = 유효
            return None
        return mm

    def update(self, now):
        """TOF_READ_MS마다 1번. 새 측정이 TOF_STALE_MS 넘게 없으면 값을 버리고 인터럽트를 지운다 (멈춤 복구)."""
        if not self.enabled:
            return
        if self._last_read is not None and utime.ticks_diff(now, self._last_read) < config.TOF_READ_MS:
            return
        self._last_read = now
        if self._last_new is None:
            self._last_new = now
        try:
            v = self.read()
        except Exception as e:
            log("warn: tof read " + repr(e))
            v = NO_NEW
        if v == NO_NEW:
            if utime.ticks_diff(now, self._last_new) > config.TOF_STALE_MS:
                self._hist = []
                try:
                    self._w(0x0086, bytes([0x01]))
                except Exception:
                    pass
            return
        self._last_new = now
        self._hist.append(v)
        if len(self._hist) > config.TOF_MEDIAN_N:
            self._hist.pop(0)

    def distance_cm(self):
        """사용자까지 거리(cm). 비활성·측정 실패 시 None."""
        if not self.enabled or not self._hist:
            return None
        valid = sorted([x for x in self._hist if x is not None])
        if len(valid) * 2 <= len(self._hist):
            return None
        return valid[len(valid) // 2] / 10
