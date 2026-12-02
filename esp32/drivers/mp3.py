# MP3 모듈 (담당: C). 포트 1 = 버스 2 (2026-12-03 C 확인). 위키 예제: Hiwonder_IIC.MP3(Hiwonder_IIC.IIC(버스))
# MP3_I2C_BUS를 먼저, 안 되면 다른 버스를 시도한다 (mainboard.py와 같은 방식. MP3는 scan()에 잘 안 잡힘 → volume()이 되는지로 판단)
# play(track) / volume(v) / pause()는 실기기에서 동작 확인함 (C, F3 박자음 테스트).
# 트랙 번호 = SD 카드 파일 번호. 번호는 config.MP3_TRACK_* 에서만 읽는다.
import config


class Mp3:
    def __init__(self):
        self._dev = None
        self.bus = None
        try:
            import Hiwonder_IIC
        except Exception:
            return
        for bus in (config.MP3_I2C_BUS, 1, 2):
            if bus is None:
                continue
            try:
                dev = Hiwonder_IIC.MP3(Hiwonder_IIC.IIC(bus))
                dev.volume(config.MP3_VOLUME)
                self._dev, self.bus = dev, bus
                return
            except Exception:
                pass

    def play(self, track):
        """track을 처음부터 재생. 모듈이 없거나 track이 None이면 False."""
        if self._dev is None or track is None:
            return False
        try:
            self._dev.play(track)
            return True
        except Exception:
            return False

    def pause(self):
        if self._dev is None:
            return
        try:
            self._dev.pause()
        except Exception:
            pass
