# 환경 세팅

## 1. PC (Windows/macOS/Linux) — 개발·테스트
```bash
conda env create -f environment.yml
conda activate pd-dog
pre-commit install
cp .env.example .env            # Windows PowerShell: Copy-Item .env.example .env
PD_DOG_MOCK_HARDWARE=true python -m pi.main
pytest pi/tests
```
PC에서는 하드웨어·Supabase adapter 대신 mock이 동작한다 (인터넷·키 불필요).

## 2. Raspberry Pi 5

### 2-1. OS·기본 설정
- Raspberry Pi OS Lite (64-bit), 호스트명 `pd-dog`, 시간대 `Asia/Seoul` (일별 집계 기준).
  - 확인됨 (2026-11-26, A): Debian 13 **trixie**, 커널 6.18, 시스템 Python **3.13.5** → `environment.yml`은 `python=3.13` ([decisions.md](decisions.md) D-007).
  - 하드웨어 인식 확인됨: `lspci`에 Hailo, `rpicam-hello --list-cameras`에 imx708(카메라 모듈 3), `vcgencmd get_throttled` = `0x0`.
- `sudo raspi-config` → I²C 켜기 (X1200 잔량 칩).
- EEPROM `PSU_MAX_CURRENT=5000`: 절차는 [2-6](#2-6-x1200-ups).
- 시리얼 권한: `sudo usermod -aG dialout,video,i2c,gpio $USER` 후 재로그인.
- 시스템 패키지 (apt):
  ```bash
  sudo apt install -y python3-picamera2 --no-install-recommends
  sudo apt install -y dkms linux-headers-rpi-2712   # ⚠️ hailo-all보다 먼저 (Hailo 드라이버 빌드용)
  sudo apt install -y hailo-all          # AI HAT+
  sudo apt install -y python3-gpiozero python3-lgpio i2c-tools   # X1200 GPIO6·I²C (2-6)
  sudo reboot
  ```
- Hailo 확인: `hailortcli fw-control identify` → `Device Architecture: HAILO8L`.
  - 확인됨 (2026-11-26, A): hailort 4.23.0, 펌웨어 4.23.0, 커널 6.18.60.
- ⚠️ Hailo PCIe 드라이버(`hailo_pci`)는 **DKMS로 커널마다 빌드**된다. dkms 없이 `hailo-all`을 깔면
  패키지는 설치돼도 모듈이 없어서 `/dev/hailo0`이 안 생기고 `hailortcli`가 아무것도 출력하지 않는다.
  - 증상 확인: `lsmod | grep hailo` 비어 있음, `modprobe hailo_pci` → "not found".
  - 해결: `sudo apt install -y dkms linux-headers-rpi-2712` → `sudo apt install --reinstall -y hailort-pcie-driver`
    → `dkms status`에 `hailo_pci/<버전>, <uname -r>, aarch64: installed` → 재부팅.
  - **커널 업데이트(`apt full-upgrade`) 후**에는 재부팅하고 `dkms status`와 `ls /dev/hailo0`을 확인한다.

### 2-2. Miniforge + conda 환경
```bash
cd ~
curl -L -O https://github.com/conda-forge/miniforge/releases/latest/download/Miniforge3-Linux-aarch64.sh
bash Miniforge3-Linux-aarch64.sh -b -p ~/miniforge3
~/miniforge3/bin/conda init bash && source ~/.bashrc
sudo apt install -y git
git clone https://github.com/Physical-Team4/parkinson-care-dog.git && cd parkinson-care-dog
conda env create -f environment.yml
conda activate pd-dog
```
- 확인됨 (2026-11-26, A): Pi 5 trixie에서 `environment.yml` 전체 설치 성공 (Python 3.13, numpy 2.5.5, pip의 vosk·mpremote 포함).

### 2-3. picamera2·libcamera·hailort를 conda에서 쓰기 (방법 A로 확인됨)
이 셋은 apt로 **시스템 Python**에 설치되고, conda-forge/pip에는 Pi용 빌드가 없거나 버전이 맞지 않는다.
먼저 확인 스크립트를 돌린다:
```bash
bash pi/scripts/check_pi_env.sh
```

**방법 A (먼저 시도): 시스템 dist-packages 경로 연결**
- 조건: conda 환경 Python과 시스템 Python의 **minor 버전이 같아야** 함 (`environment.yml`의 `python=` 값).
- `check_pi_env.sh --link`가 conda 환경의 site-packages에 `pd_dog_system.pth`를 만들어
  `/usr/lib/python3/dist-packages`를 경로 **맨 뒤**에 추가한다 (conda 패키지가 우선).
- 알려진 문제: conda의 `libstdc++`가 시스템 것보다 오래되면 `libcamera` import 시 `GLIBCXX_... not found`.
  → `conda install -c conda-forge "libstdcxx-ng>=13"` 또는 `LD_PRELOAD=/usr/lib/aarch64-linux-gnu/libstdc++.so.6`.

**방법 B: Pi에서만 venv (방법 A 실패 시, 팀 상의 필요)**
```bash
python3 -m venv --system-site-packages ~/pd-dog-venv
~/pd-dog-venv/bin/pip install -r pi/requirements-pi.txt   # TODO: environment.yml에서 생성
```
- PC는 conda, Pi는 venv로 갈리게 되므로 **결정 전에 팀에 알릴 것** ([todo.md](todo.md)).

**numpy 충돌 확인**
방법 A에서는 conda numpy와 시스템(apt) numpy가 둘 다 경로에 있다. `.pth`가 시스템 경로를 맨 뒤에 붙이므로
정상이면 **conda numpy**가 불린다. `check_pi_env.sh`가 picamera2·hailo_platform import 후의 `numpy.__file__`과
시스템 numpy 버전을 출력한다.
- `numpy.__file__`이 `$CONDA_PREFIX/...` → 정상.
- `/usr/lib/python3/dist-packages/...` → 시스템 numpy가 먼저 불림. `python -c "import sys; print(sys.path)"`로
  `pd_dog_system.pth` 경로가 맨 뒤인지, `PYTHONPATH`에 시스템 경로가 들어가 있지 않은지 확인.
- import 중 `numpy.dtype size changed`, `module compiled against ABI version ...`, `_ARRAY_API not found` 같은 오류
  → apt 확장 모듈(libcamera·simplejpeg·hailort 바인딩 등)은 **시스템 numpy 버전으로 빌드**돼 있어서 conda numpy와
  major(1.x/2.x)가 다르면 깨진다. 정리 방법 (위에서부터 시도):
  1. `environment.yml`의 numpy를 시스템 numpy와 같은 major.minor로 고정 (예: 시스템이 2.2.x면 `numpy=2.2`) 후
     `conda env update -f environment.yml --prune`. 고정했으면 이 섹션과 [decisions.md](decisions.md)에 기록.
  2. 그래도 안 되면 conda numpy를 빼고 시스템 numpy를 쓰는 방법은 쓰지 않는다 (conda 패키지들이 깨짐) → 방법 B 검토.

**결과 (2026-11-26, A): 방법 A 성공.** 추가 명령 없이 `bash pi/scripts/check_pi_env.sh --link` 한 번이면 된다.
- [x] picamera2 import: ✅
- [x] libcamera import: ✅ (libcamera v0.8.0, `GLIBCXX` 오류 없음)
- [x] hailo_platform import: ✅ (hailort 4.23.0)
- [x] numpy: **conda 2.5.5**가 불림 (시스템 2.2.4). 둘 다 2.x라 ABI 오류 없음 → 고정 안 함
- [x] 실제 동작: conda 환경에서 `Picamera2` 640×480 RGB888 프레임 1장 `capture_array()` → `(480, 640, 3) uint8`,
  `hailo_platform.VDevice()` 열기·해제 성공 (프레임은 메모리에서 확인 후 폐기)

동작 확인 명령 (Pi, `pd-dog` 환경):
```bash
python -c "
from picamera2 import Picamera2
cam = Picamera2()
cam.configure(cam.create_preview_configuration(main={'size': (640, 480), 'format': 'RGB888'}))
cam.start(); f = cam.capture_array(); cam.stop(); cam.close()
print('camera ok', f.shape, f.dtype); del f
from hailo_platform import VDevice
d = VDevice(); print('hailo ok'); d.release()
"
```
- conda나 apt 업데이트로 numpy major가 달라지면(예: conda numpy 3.x) 위 명령을 다시 돌려 확인한다.
- 2026-11-27 `opencv` 추가 후 `conda env update -f environment.yml --prune` (반드시 `conda activate pd-dog` 상태에서 확인):
  `check_pi_env.sh` 모두 ✅, numpy conda 2.5.5 그대로, OpenCV **5.1.0** (`cv2.aruco` 있음), `pytest pi/tests` 71 passed. PC도 같은 버전.

### 2-3-1. AI HAT+ 13T = Hailo-8L
- AI HAT+ 13 TOPS의 칩은 **Hailo-8L**이다 (`lspci`에는 "Hailo-8"로 나올 수 있음 → `hailortcli fw-control identify`의
  Device Architecture가 `HAILO8L`인지 확인).
- **`.hef`는 hailo8l 대상으로 컴파일된 것만 사용한다.** Hailo-8(26T)용 `.hef`는 Hailo-8L에서 로드되지 않거나
  제대로 동작하지 않는다. Model Zoo에서 받을 때도 `hailo8l` 폴더·파일을 고르고, DFC로 변환할 때도 대상 `hailo8l`.

### 2-3-2. pose 모델 받기·벤치마크 (담당 A)
가중치(`.hef`)는 레포에 넣지 않고 `~/pd-dog-models/hailo8l/`에 받는다 (`PD_DOG_MODEL_DIR`로 바꿀 수 있음).

**Model Zoo 버전 고르기**: Hailo-8L용 기성 모델은 Model Zoo **v2.x** 브랜치에 있다 (master v5.x는 Hailo-10/15 전용).
`.hef`는 컴파일한 DFC 버전에 따라 설치된 HailoRT에서 안 열릴 수 있는데, 공식 문서에 HailoRT 4.23 ↔ Model Zoo 버전
대응표가 없다 (CHANGELOG는 v2.15 = HailoRT 4.21까지만 적혀 있음, 2026-11-26 확인). 그래서 실제로 열어 보고 고른다:
```bash
bash pi/scripts/download_models.sh --probe                 # 버전별 yolov8s_pose를 받아 hailortcli parse-hef로 열어 봄
MZ_VERSION=v2.xx.0 bash pi/scripts/download_models.sh      # ✅ 나온 가장 높은 버전으로 yolov8s_pose, yolov8m_pose 받기
```
- 받은 파일마다 `parse-hef`로 열리는지·대상이 HAILO8L인지 확인하고, 출처 URL·sha256을 `SOURCES.txt`에 남긴다.
- `.env`에 `POSE_HEF=hailo8l/yolov8m_pose.hef` (모델 선택 전에는 비워 둠 → 비전 끔). s는 걸린 옷을 사람으로 자주 잡음 → m 권장 ([D-013](decisions.md)).
- 결과 (2026-11-26, A, HailoRT 4.23.0): `--probe`에서 **v2.12.0 ~ v2.20.0 모두** yolov8s_pose가 열리고 대상 HAILO8L.
  가장 높은 **v2.20.0** 사용.
  - yolov8s_pose.hef sha256 `bff48661fd1b5085f256bcdcb5b460938f3f24a7421f189cfbbd74b74065d0d7`
  - yolov8m_pose.hef sha256 `0b2a97b8a9d0cf8ff5b7ccbebc41083d39026ff5b79f67cbc3a6c5292aa9384a`
  - `hailortcli run` (칩 단독, 기본 옵션): yolov8s_pose **62.59 FPS**, yolov8m_pose **30.40 FPS** ✅ 둘 다 실행됨.
  - `bench_pose` 첫 실행: 출력 9개 = stride 8·16·32 × (64·1·51), **cls는 칩에서 sigmoid 적용됨, kpt conf는 아님**
    (`pose 출력 sigmoid 적용: cls=False kpt_conf=True`). 640×480 카메라는 초당 30프레임에서 막힘 (캡처 대기 ~18ms).

**가구 검출 확인용 모델** (선택): `MZ_VERSION=v2.20.0 bash pi/scripts/download_models.sh yolov8s` → `python -m pi.scripts.furniture_check --help`

**벤치마크** (레포 루트, `pd-dog` 환경) → 출력 마지막 줄을 [benchmarks.md](benchmarks.md) 표에 붙인다:
```bash
hailortcli run ~/pd-dog-models/hailo8l/yolov8s_pose.hef                          # (참고) 칩 단독 FPS
python -m pi.scripts.bench_pose --hef ~/pd-dog-models/hailo8l/yolov8s_pose.hef   # 60초: FPS·지연
python -m pi.scripts.bench_pose --hef ~/pd-dog-models/hailo8l/yolov8s_pose.hef --seconds 600   # 10분: 발열
```
- 카메라 기본 640×480 (모델 입력 640×640에 위아래 패딩만). 프레임은 메모리에서 처리 후 버리고 파일로 쓰지 않는다.
- 첫 실행 로그의 `pose 출력 sigmoid 적용: cls=… kpt_conf=…`와 출력 shape을 기록해 둔다 (모델 버전마다 다를 수 있음).

**개발용 뷰어** — 노트북 브라우저에서 인식 결과를 실시간으로 본다 (영상 예외 범위: [decisions.md](decisions.md) D-011):
```bash
# Pi
python -m pi.scripts.pose_viewer --hef ~/pd-dog-models/hailo8l/yolov8s_pose.hef           # 뼈대만 (검은 배경)
python -m pi.scripts.pose_viewer --hef ~/pd-dog-models/hailo8l/yolov8s_pose.hef --video   # 카메라 화면 + 뼈대
# 노트북 (다른 터미널, 켜 둔 채로)
ssh -L 8765:127.0.0.1:8765 <user>@<pi 주소>
# 브라우저: http://localhost:8765
```
- 화면 옆에 FPS, 단계별 ms, 사람별 검출 점수·키포인트 평균 신뢰도·몸통 각도·bbox 비율이 나온다 (표시용).
- 끝낼 때 Pi에서 Ctrl+C. 화면 저장·녹화 기능은 없다.
- `--markers`: 로봇 이동 마커(ArUco)를 보라색 테두리·번호로 표시하고 패널에 한 변(px)·가로 위치·인식 시간(ms)을 보여준다.
  `.env`에 `MARKER_SIZE_CM`·`CAMERA_FOCAL_PX`가 있으면 거리·방향도 나온다 ([navigation.md](navigation.md) §11).
  `SLEEP_MARKER_IDS`·`SLEEP_HOURS`가 있으면 같은 마커로 잠자리 판단도 하고, 사람 이름표에 "잠자리"가 붙는다.
- `--markers-only`: AI HAT+(Hailo)가 없는 Pi용. 포즈 추론·F6·F7 판정 없이 카메라 + 마커만 표시한다 (`--hef` 불필요, 같이 쓰면 오류).
  `python -m pi.scripts.pose_viewer --markers-only --video`. 눈으로 확인하는 용도이고, 인식률·초점거리 같은 수치는 `marker_test.py`로 잰다.
  화면을 보면서 재려면 `--marker-cm 12 --at-cm 100 --target-id 1 --note "정면"`을 붙이고 터미널에서 Enter
  (3초 준비 → 기본 10초, `150 형광등 30도`처럼 거리·메모를 바꿔 반복). 결과는 marker_test.py와 같은 계산이고 "스트리밍 병행"으로 표시된다.
- `--log`: 판정 기록을 `logs/vision-날짜-시각.jsonl`에 남긴다 (프레임마다 검출 점수·박스·사람 번호·상태, 알람).
  **영상·사진·키포인트는 기록하지 않는다.** `logs/`는 커밋 금지(.gitignore). 뷰어 터미널에 메모를 치고 Enter
  (`v3 바닥 눕기 시작`) → 기록에 표시된다. 끝낸 뒤 `python -m pi.scripts.vision_log`(가장 최근 기록 요약)를 실행해
  출력만 공유하면 된다: 생긴 번호 수·사람별 시간·움직임(박스 중심 최대 이동·1초 이동·높이 변화, 키 대비)·사람 수 변화·
  후보(가짜 가능) 검출 점수와 위치·메모 구간별 사람 수·메모와 알람 시간순.

### 2-4. ESP32 시리얼 포트 고정 (TODO)
`/dev/ttyUSB0` 번호가 바뀔 수 있으니 udev 규칙으로 `/dev/pd-dog-esp32` 고정 예정.
`udevadm info -a /dev/ttyUSB0`로 idVendor/idProduct 확인 후 `/etc/udev/rules.d/99-pd-dog.rules` 작성.

### 2-5. 실행·자동 시작
직접 실행 (SSH, 개발 중):
```bash
bash pi/scripts/run.sh          # = conda activate pd-dog && python -m pi.main
```
**자동 시작 (systemd 서비스 `pd-dog`, 2026-12-02 A)** — 전원을 켜면 SSH 없이 앱이 뜨고, 오류로 죽으면 5초 뒤 다시 켜진다 (5분에 10번까지).
```bash
bash pi/scripts/install_service.sh install     # 서비스 만들기 + 부팅 시 켜기 + 지금 시작 (sudo 비밀번호 물음)
journalctl -u pd-dog -f                        # 로그 보기 (Ctrl+C로 보기만 끝, 앱은 계속)
sudo systemctl stop pd-dog                     # 잠깐 멈춤 (다음 부팅에는 다시 켜짐)
sudo systemctl start pd-dog                    # 다시 켜기 / restart = 코드 pull 뒤 반영
sudo systemctl disable pd-dog                  # 부팅 시 자동 시작 끄기 (개발 기간)
bash pi/scripts/install_service.sh status      # 상태 + 최근 로그 30줄
bash pi/scripts/install_service.sh uninstall   # 서비스 지우기
```
- 서비스는 지금 사용자·레포 위치·conda 위치로 만들어진다 (레포를 옮기면 `install`을 다시). `.env`는 그대로 레포 루트에서 읽는다.
- 부팅 직후 10초 기다린 뒤 시작한다 (카메라·MechDog USB·와이파이). ESP32가 늦게 잡혀도 앱이 시리얼을 다시 연결한다.
- **개발 스크립트**(`nav_approach`·`load_test`·`pose_viewer`·`vad_check` 등)는 카메라·시리얼·마이크를 같이 못 쓴다 → 먼저 `sudo systemctl stop pd-dog`, 끝나면 `start`.
- `git pull`로 코드를 바꾼 뒤에는 `sudo systemctl restart pd-dog`.
- 멈출 때(stop·재부팅) 앱은 SIGTERM을 받아 이동을 멈추고(nav_stop) 명령 결과를 기록한 뒤 끝난다.
- 배터리 10% 미만 종료(2-6)는 앱이 OS를 끄므로, 충전 후 다시 켜면 앱도 자동으로 뜬다.
- ESP32 포트 번호가 바뀌면(`/dev/ttyUSB0`↔`1`) 앱이 못 찾는다 → 2-4 udev 고정 (TODO).

### 2-6. X1200 UPS
부품·충전 방법은 [hardware.md](hardware.md#전원), 배터리 셀 선택 이유는 [decisions.md](decisions.md) D-008.

**1) EEPROM 전류 한도** — X1200은 Pi 5 공식 27W 어댑터처럼 5A를 알리지 않으므로 직접 설정.
그대로 두면 USB 출력이 600mA로 제한되고 "전원 부족" 경고가 뜰 수 있다.
```bash
sudo rpi-eeprom-config --edit
#   [all] 아래 맨 끝에 한 줄 추가:  PSU_MAX_CURRENT=5000
#   nano 저장: Ctrl+O → Enter → Ctrl+X
sudo reboot
sudo rpi-eeprom-config | grep PSU_MAX_CURRENT    # 재부팅 후 확인
```
값 5000은 X1200 위키에서 재확인 (todo.md).

**2) I²C 잔량 칩 확인** (2-1에서 I²C를 켠 뒤)
```bash
i2cdetect -y 1          # 표에 36 이 보이면 OK
```

**3) GPIO6 전원 감지 극성 실측** → `.env`의 `X1200_PLD_POWER_OK_LEVEL`
레포 루트, `pd-dog` 환경에서:
```bash
python -m pi.app.adapters.x1200
```
1초마다 `SOC`·`VCELL`·`GPIO6`·`CPU` 값이 나온다. X1200 USB-C 충전기를 꽂았다 뺐다 하며 `GPIO6` 값을 본다.
충전기를 꽂았을 때 값(0 또는 1)을 Pi의 `.env`에 `X1200_PLD_POWER_OK_LEVEL=<값>`으로 넣는다.
비워 두면 전원 감지와 `pi_charging`이 꺼진다 (null). 결과는 이 섹션에 기록:
- [x] `i2cdetect` 0x36: 잔량 칩 읽힘 (A Pi, 2026-12-02 — `python -m pi.app.adapters.x1200`에서 SOC·VCELL 출력)
- [ ] SOC·VCELL이 멀티미터 전압과 맞는지: (결과) — A Pi 2026-12-02: SOC 16.5%, VCELL 3.52V(배터리)·3.95V(충전 중), SOC는 몇 분간 그대로
- [x] 충전기 연결 시 GPIO6 = **1** (A Pi, 2026-12-02. 꽂으면 1, 빼면 0) → `.env` `X1200_PLD_POWER_OK_LEVEL=1`
- [x] EEPROM `PSU_MAX_CURRENT=5000` 적용 확인 (A Pi, 2026-12-02)
- [x] 안전 종료 권한 (아래 4) `visudo -c` OK, `sudo -n shutdown --help` OK (A Pi, 2026-12-02)
- [x] 충전 시간 (A Pi, 2026-12-02, 27W PD → X1200 USB-C): SOC **0.8% (16:37) → 89.6% (17:41), 64분**, 평균 약 1.4%/분.
  완충(100%)까지 시간은 미측정. 끝부분은 충전이 느려지므로 **0→100% 약 1시간 30분 안팎**으로 잡는다 (실측하면 갱신).

**4) 안전 종료 권한** — 앱이 배터리 10% 미만에서 `sudo -n /usr/sbin/shutdown -h now`를 실행한다.
비밀번호 없이 이 명령 하나만 허용 (`<user>`는 Pi 사용자 이름):
```bash
echo '<user> ALL=(root) NOPASSWD: /usr/sbin/shutdown' | sudo tee /etc/sudoers.d/pd-dog-shutdown
sudo chmod 440 /etc/sudoers.d/pd-dog-shutdown
sudo visudo -c                       # 문법 확인 (오류면 바로 지울 것)
sudo -n /usr/sbin/shutdown --help >/dev/null && echo OK
```

**배터리 정책** (`pi/app/services/power.py`, 값은 `pi/app/config.py`):

| 조건 | 동작 |
|---|---|
| 잔량 < 20% | ESP32에 `pi_low` 1번 → 경보 모드 준비 + MP3 안내. 25% 이상 회복·충전 시 다시 보낼 수 있음 |
| 잔량 < 10%가 5초 간격 3번 연속 (충전 중 제외) | ESP32에 `shutdown` → 대기열 재전송 시도 → 대기열 닫기 → OS 종료 |
| 외부 전원 차단 3번 연속 | `PI_SHUTDOWN_ON_POWER_LOSS=true`일 때만 위와 같이 종료 (기본 꺼짐, todo.md) |

- 대기열(SQLite)은 알람이 생길 때마다 바로 디스크에 저장되므로 종료 후 다음 부팅에 재전송된다.
- 대시보드 battery_low 알람은 DB 트리거가 `robot_status`에서 만든다 (Pi가 따로 안 보냄).

### 2-7. USB 핀마이크 입력 볼륨 (2026-11-27, A 측정 → B 확인)
**증상(팀원 보고)**: 녹음 소리가 아주 작고, 바로 앞에서 손가락을 튕겨도 찢어지는 소리가 안 남. 녹음 후 5배 증폭하면 잡음도 같이 커짐.
**원인**: ALSA **입력 볼륨(Mic Capture Volume)이 낮았음**. 녹음한 뒤에 숫자로 키우면 잡음까지 같이 커지므로, 녹음 단계(하드웨어)에서 올려야 한다.

마이크: 일체형 USB 핀마이크(라발리에). `lsusb`에 `AB13X Headset Adapter`, `arecord -l`에 `card 2: AB13X USB Audio`로 보인다 (카드 번호는 바뀔 수 있음).

**설정** (Pi, 마이크를 꽂은 상태)
```bash
arecord -l                          # card 번호 확인
alsamixer -c 2                      # F4(Capture) → Mic를 80%로, 아래 빨간 CAPTURE가 켜져 있는지(Space) → Esc
amixer -c 2 contents                # 확인: Mic Capture Switch=on, Mic Capture Volume≈7433/8191 (0~32dB 중 약 29dB)
sudo alsactl store                  # 재부팅 후에도 유지
```
- **80~90% 권장.** 80%에서 바로 앞 손가락 튕김이 이미 최대치(0 dBFS)에 닿으므로, 100%는 가까이서 크게 말할 때 소리가 찢어질 수 있다.
- `alsamixer`의 F3(Playback) 화면 `Mic`는 마이크 소리를 스피커로 들려주는 볼륨이라 녹음과 무관하다.

**측정 결과 (볼륨 80%, `pd-dog` 환경, 저장 없이 0.25초마다 dBFS)**

| 상황 | RMS (dBFS) | 최고 (dBFS) |
|---|---|---|
| 조용할 때 (잡음) | -60 ~ -65 | -48 ~ -55 |
| 30cm에서 "아~" | -37 ~ -45 | -28 ~ -35 |
| 바로 앞 손가락 튕김 | -15 ~ -37 | **-5 ~ 0** |

- 30cm에서 목소리와 잡음 차이 약 20dB → 양호.
- **1~2m(로봇과 사람 사이 거리)는 부족할 수 있다**: 거리가 2배마다 약 6dB 작아져 1m 약 -50, 2m 약 -56 dBFS로 예상 → 잡음과 차이 5~15dB.
  실측·Vosk 인식률 확인 필요 ([todo.md](todo.md)). 핀마이크는 입 가까이(15~20cm) 다는 용도라 원거리에 약하다.
- 볼륨을 올려도 잡음이 같이 올라가 목소리·잡음 차이는 거의 그대로다. 차이를 벌리려면 잡음원(Pi 쿨러 팬, MechDog 서보)에서
  마이크를 떨어뜨리거나 원거리용 마이크를 쓴다.
- **F4 dB 보정**: 입력 볼륨을 바꾸면 측정 dB도 바뀐다 → 볼륨을 고정한 **뒤에** 소음계로 `calibration_offset_db`를 정한다.

측정 스크립트 (음성 원본 저장 없음, 메모리에서 계산 후 버림):
```bash
conda activate pd-dog
python - <<'EOF'
import sounddevice as sd, numpy as np, time
dev = next(i for i, d in enumerate(sd.query_devices()) if "AB13X" in d["name"] and d["max_input_channels"] > 0)
sr = int(sd.query_devices(dev)["default_samplerate"])
db = lambda v: 20 * np.log10(max(float(v), 1e-10))
def cb(indata, frames, t, status):
    x = indata[:, 0]
    print(f"RMS {db(np.sqrt(np.mean(x * x))):6.1f}  최고 {db(np.max(np.abs(x))):6.1f}")
with sd.InputStream(device=dev, channels=1, samplerate=sr, blocksize=sr // 4, callback=cb):
    time.sleep(20)
EOF
```

**앱 마이크 설정 (`.env`, `pi/app/adapters/microphone.py`)**
- `MIC_DEVICE`: 장치 이름 일부(예: `AB13X`) 또는 번호. 카드 번호는 바뀔 수 있어 이름을 권장. 비우면 마이크 끔 (경고).
- `MIC_SAMPLE_RATE`: 비우면 장치 기본값 (AB13X 48000). 음성 인식용 신호는 항상 16kHz로 변환한다 (44.1kHz 장치도 가능).
- `MIC_GAIN`: 음성 인식 경로 임시 증폭. 비우면 1.0(끔). **F4 측정용 원본에는 적용하지 않는다.**
  장비마다 다르므로 각자 `.env`에만 둔다 (D-014 제안). 공통 기본값은 1(증폭 없음)이고, 최종 시연 장비(A)는 비우거나 1로 둔다.
  B는 교체받은 AB13X도 수음이 개선되지 않아 기존 AB13X를 개발용으로 쓰고, 개인 `.env`에만 `MIC_GAIN=5`를 임시로 둔다 (ALSA 100%).
  추가 마이크 구매·실험은 하지 않는다 ([검증 기록](validation/2026-11-30-mic-replacement-validation.md), 2026-11-30).
  2026-12-01 같은 발화 비교에서 gain 1 → 5로 VAD 검출이 19/25 → 22/25로 늘어 B 장비는 `MIC_GAIN=5`를 유지한다
  (VAD 0.4 / 0.3 / 150ms. Phase 4 비교와 결과가 다른 점과 조건 차이는 [증폭 비교 기록](validation/2026-12-01-voice-vad-gain-validation.md)).

확인 스크립트 (음성 저장 없음, `pi.main`·Supabase·시리얼 안 씀):
```bash
python -m pi.scripts.voice_check --list                     # 입력 장치 목록
python -m pi.scripts.voice_check --device AB13X --gain 5    # 20초 동안 원본/증폭 후 dBFS, 클리핑 비율, 버퍼 초과·overflow
```
`--device`·`--gain`은 그 실행에만 쓰고 `.env`는 바꾸지 않는다. 끝나면 변환 비율(기대 1/3 = 48k→16k), 클리핑, 누락 샘플 요약을 출력한다.

**내 장비에 맞는 증폭·VAD 값 정하기** (공통 기본값은 바꾸지 않고, 각자 `.env`에만 둔다. D-014 제안)
| 설정 | 공통 기본값 (코드) | B 장비 (AB13X, 5cm, 2026-12-01) |
|---|---|---|
| `MIC_GAIN` | 1 (증폭 없음) | 5 |
| `VAD_THRESHOLD` / `VAD_NEG_THRESHOLD` / `VAD_MIN_SPEECH_MS` | 0.5 / 0.35 / 250 | 0.4 / 0.3 / 150 |
| `VAD_STATE_RESET` | true | true (그대로) |

1. 먼저 ALSA 입력 볼륨을 정한다 (위 2-7). 증폭은 볼륨으로 부족할 때만.
2. `voice_check --device <장치> --gain N`으로 평소보다 크게 말해도 **증폭 후 클리핑이 0%(또는 거의 0)**인 N을 찾는다.
3. `vad_check --device <장치> --gain N --asr`로 명령어 몇 개와 비명령 문장·손뼉을 말해 보고, 명령어는 검출되고 비명령은 명령으로 나오지 않는지 본다.
   잘 안 잡히면 `--threshold`·`--neg-threshold`·`--min-speech-ms`를 그 실행에만 바꿔 본다.
4. 정한 값을 자기 `.env`에 쓰고, 옵션 없이 `vad_check`를 실행해 첫 줄의 `gain`과 `VAD · 시작 / 끝 · 최소 발화` 값이 `.env`와 같은지 확인한다.
- 정상 마이크(A 장비)는 증폭 없이(1) 충분할 수 있다. B 값은 B 장비 기준이라 그대로 복사하지 않는다.

## 3. Supabase (D가 1회)
1. Supabase에서 프로젝트 생성 (리전: 서울 `ap-northeast-2` 권장).
2. SQL Editor에서 [db/migrations/](../db/migrations/) 001 → 004 순서대로 실행 ([db/README.md](../db/README.md)).
   004가 pg_cron 때문에 실패하면 Database → Extensions에서 `pg_cron` 켜고 다시 실행.
3. Authentication → Sign In / Providers: **공개 가입 끄기**. 보호자·치료사는 Users → Invite로 추가 후
   SQL Editor: `insert into care_team (user_id, role) values ('<사용자 uuid>', 'guardian');`
4. Project Settings → API Keys에서 키 확인 후 각자의 `.env`에만 넣기 (커밋 금지):
   - `SUPABASE_URL`
   - `SUPABASE_ANON_KEY` → 대시보드 (새 프로젝트면 publishable 키)
   - `SUPABASE_SERVICE_ROLE_KEY` → **Pi에만** (새 프로젝트면 secret 키). 메신저·카톡 등으로 공유하지 말고 직접 입력
5. Realtime → Settings: "Allow public access" 끄기 (private 채널만 사용).
6. 적용 기록을 [decisions.md](decisions.md) "DB 적용 기록"에 남기기.

### 3-1. 로컬 Supabase로 테스트 (선택, 각자 PC)
클라우드 Supabase 없이 내 PC의 Docker에서 Supabase를 띄워 마이그레이션·RLS·API를 시험한다.
하드웨어와 무관하므로 Docker 사용 OK ([decisions.md](decisions.md) D-006). Docker Desktop 실행 필요.

```bash
# 레포 루트에서. supabase/ 폴더는 개인용 → 커밋하지 않게 .git/info/exclude에 '/supabase/' 추가
npx -y supabase@2.122.1 init --with-vscode-settings=false --with-intellij-settings=false
npx -y supabase@2.122.1 start -x storage-api,imgproxy,edge-runtime,logflare,vector,supavisor
npx -y supabase@2.122.1 status      # URL·로컬 키 확인 (로컬 전용 기본값)
npx -y supabase@2.122.1 stop        # 끄기 (데이터 유지). 지우려면 stop --no-backup
```

마이그레이션 적용 (로컬 DB 컨테이너의 psql 사용, 001 → 004 순서):
```bash
for f in db/migrations/*.sql; do
  docker exec -i supabase_db_parkinson-care-dog psql -U postgres -d postgres -v ON_ERROR_STOP=1 < "$f"
done
```
- 로컬 Studio: http://localhost:54323
- 로컬 API: http://localhost:54321 → 로컬 테스트 때만 `.env`의 `SUPABASE_URL`·키를 `status`에 나온 값으로

### 3-2. Claude Code에 로컬 Supabase MCP 연결 (선택, 각자 PC)
레포 루트에 `.mcp.json`을 만든다 (`.gitignore`에 있음, 커밋 금지):
```json
{
  "mcpServers": {
    "supabase-local": { "type": "http", "url": "http://localhost:54321/mcp" }
  }
}
```
- 로컬 Supabase가 켜져 있어야 연결된다. Claude Code를 다시 열면 이 서버를 쓸지 묻는다 → 허용.
- 로컬 MCP는 로그인 없이 로컬 DB 전체에 접근한다. **클라우드(실제 데이터) 프로젝트에 연결할 때는 `read_only=true`로.**

## 4. ESP32
[esp32/README.md](../esp32/README.md) 참고.

## 5. 모델 파일
가중치는 레포에 넣지 않는다. `PD_DOG_MODEL_DIR`(기본 `~/pd-dog-models`)에 받는다.
받는 명령: `pi/scripts/download_models.sh` (TODO: A·B가 모델 확정 후 작성).
Hailo용 `.hef`는 hailo8l 대상만 ([2-3-1](#2-3-1-ai-hat-13t--hailo-8l)).

### Silero VAD 모델 (음성 Phase 4, B, 2026-11-30)
- 실행: `onnxruntime==1.32.0` (CPU). 기존 Python 3.13.18·NumPy 2.5.5는 그대로, 새로 설치된 것은 onnxruntime·flatbuffers·protobuf뿐.
  Pi는 환경 전체 update 없이 `pip install onnxruntime==1.32.0`만 (`--prune` 금지).
- 모델: silero-vad **v6.2.3** `silero_vad.onnx` (MIT), 입력 `input`(1, 576)·`state`(2, 1, 128)·`sr`(int64) → `output`·`stateN`.
  ```bash
  mkdir -p ~/pd-dog-models && curl -sSfL -o ~/pd-dog-models/silero_vad.onnx     https://raw.githubusercontent.com/snakers4/silero-vad/v6.2.3/src/silero_vad/data/silero_vad.onnx
  sha256sum ~/pd-dog-models/silero_vad.onnx   # 1a153a22f4509e292a94e67d6f9b85e8deb25b4988682b7e174c65279d8788e3
  ```
- 실제 모델 테스트용 공개 음성 샘플 (같은 저장소 `tests/data/test.wav`, 16kHz 모노 60초). 없으면 `pi/tests/test_vad.py`의 실제 모델 테스트를 건너뛴다.
  ```bash
  mkdir -p ~/pd-dog-models/samples && curl -sSfL -o ~/pd-dog-models/samples/silero_test.wav     https://raw.githubusercontent.com/snakers4/silero-vad/v6.2.3/tests/data/test.wav
  sha256sum ~/pd-dog-models/samples/silero_test.wav   # 89f17d9c94c4b31eb320f424628bcbc920abaddbee6e2760fd868bfb1d9a2e47
  ```
- 확인: `python -m pi.scripts.vad_check --wav ~/pd-dog-models/samples/silero_test.wav` (파일), `python -m pi.scripts.vad_check --device AB13X` (마이크). 음성 저장 없음.

### SenseVoiceSmall 음성 명령 모델 (음성 Phase 5, B, 2026-11-30)
- 실행: `sherpa-onnx==2.0.1` (Apache-2.0, 2026-10-26 버전). 새로 설치되는 것은 `sherpa-onnx`·`sherpa-onnx-core`뿐, NumPy·onnxruntime 그대로.
  Pi는 환경 전체 update 없이 `pip install sherpa-onnx==2.0.1`만 (`--prune` 금지).
- 모델: `sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17` (FunAudioLLM/SenseVoice 변환, 약 230MB).
  가중치 라이선스는 **FunASR Model License** (사용·수정·공유 가능, 출처와 모델 이름 표기). 코드(SenseVoice)는 MIT.
  ```bash
  cd ~/pd-dog-models && curl -sSfL -O     https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17.tar.bz2
  sha256sum sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17.tar.bz2   # 7d1efa2138a65b0b488df37f8b89e3d91a60676e416f515b952358d83dfd347e
  tar xjf sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17.tar.bz2 && rm sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17.tar.bz2
  sha256sum sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17/model.int8.onnx   # c71f0ce00bec95b07744e116345e33d8cbbe08cef896382cf907bf4b51a2cd51
  ```
- **주의**: 이름이 비슷한 `...-int8-2025-09-09`는 광둥어로 미세조정한 다른 모델이다 (한국어를 지정해도 광둥어로 판정). 받지 말 것.
- 자원 (Pi 5, 측정 2026-11-30): 모델 로드 1.8초, 메모리(RSS) 약 +485MB, 발화당 인식 평균 75ms (최대 130ms).
- 확인: `python -m pi.scripts.vad_check --device AB13X --gain 1 --threshold 0.4 --neg-threshold 0.3 --min-speech-ms 150 --asr` (음성 저장 없음).
- **원격 인식 (운영 기본, [D-018](decisions.md))**: 시연·운영 Pi는 `.env`에 `STT_BACKEND=remote`를 둔다 (코드 기본값은 개발·테스트용 `local`).
  `STT_BACKEND=remote`면 Pi는 모델을 올리지 않고, VAD가 자른 발화를 Windows PC의 STT 서버로 보낸다.
  최종 장비 설정·검증 순서: [voice-final-device-guide.md](voice-final-device-guide.md).
  서버 설치·실행·방화벽: [pc/stt_server/README.md](../pc/stt_server/README.md). Pi는 `pip install websockets==17.4`만 추가 (환경 전체 update 금지).
  `.env`: `STT_BACKEND=remote`, `STT_SERVER_URL=ws://<PC주소>:6006`, `STT_TIMEOUT_S`(기본 2.0). 서버 연결 실패 시 명령 미실행 (Pi 모델로 바꾸지 않음).
