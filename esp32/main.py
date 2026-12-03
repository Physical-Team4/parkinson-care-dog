# MechDog 진입점: 모드 루프. 블로킹 없이 각 서비스의 tick()을 짧게 돈다.
import utime

import config
from controllers.serial_cmd import SerialCommands, log
from controllers.heartbeat import Heartbeat
from drivers.battery import Battery
from drivers.buzzer import Buzzer
from drivers.eyes import Eyes
from drivers.laser import Laser
from drivers.mp3 import Mp3
from drivers.sonar import Sonar
from drivers.vl53l1x import VL53L1X
from services.gait import Gait
from services.rhythm import Rhythm
from services.medication import Medication
from services.nav import Nav
from services.tilt import Tilt
from services.touch import Touch


def main():
    laser = Laser(config.LASER_PIN)
    laser.off()
    hb = Heartbeat(config.PI_TIMEOUT_MS)
    mp3 = Mp3()
    gait = Gait()
    eyes = Eyes()
    buzzer = Buzzer()
    medication = Medication(mp3, eyes, buzzer)
    touch = Touch(medication, mp3, eyes, buzzer)
    battery = Battery(log)
    tilt = Tilt(log)
    # ToF는 MechDog(Gait)·IIC1 장치(눈·IMU)를 다 만든 뒤 초기화 (2026-12-03 A: 먼저 초기화하면 측정이 멈춘 채 남음)
    rhythm = Rhythm(laser, gait, mp3, VL53L1X())
    nav = Nav(gait, rhythm, hb, tilt, Sonar(eyes.dev))
    serial = SerialCommands(hb, rhythm, medication, mp3, buzzer, nav)

    last_status = 0
    try:
        while True:
            now = utime.ticks_ms()
            serial.poll()
            rhythm.guard_pi(hb.pi_alive(), now)   # Pi 끊김(USB 분리·Pi 멈춤·shutdown) → 보행 정지
            rhythm.tick(now)
            medication.tick(now, serial, hb)
            buzzer.tick(now)
            touch.tick(now, serial, hb)
            eyes.tick(now)                       # 못 쓴 눈 색 다시 쓰기 (drivers/eyes.py)
            tilt.tick(now)
            nav.tick(now)
            if utime.ticks_diff(now, last_status) >= config.STATUS_INTERVAL_MS:
                serial.send_status(rhythm, laser, battery, tilt, now)
                last_status = now
            utime.sleep_ms(5)
    except Exception as e:
        log("crash " + repr(e))
        raise
    finally:
        nav.stop("exit")
        laser.off()


main()
