# 최종 장비(A) 음성·F4 설정과 실기기 검증 가이드

작성: B (2026-12-03). 최종 시연은 A 장비에서 한다 (D-014). 이 문서는 A 장비에 음성 명령과 F4 발성 안내를 켜고 확인하는 순서다.
- 음성 명령: Pi 마이크 → Silero VAD → PC STT 서버(SenseVoiceSmall, D-018) → 발화 전체가 명령어와 같을 때만 동작.
- F4: 대시보드 F4 카드 → Pi 안내 순서 → ESP32 `sound` → MechDog MP3 모듈 (마이크 안 씀, 측정 없음, D-016).
- F5(화자 인식)는 제외다 (D-021). 등록·화자 확인 단계는 없다.
- 레이저는 연결하지 않은 상태를 전제로 한다.

**B 장비 값은 참고용이다.** B 마이크(AB13X)는 수음이 약해 증폭·VAD 값을 따로 맞췄다. A 장비는 3절 순서로 자기 값을 정한다.

## 1. 준비물

| 항목 | 내용 |
|---|---|
| Pi 코드 | 최신 main (`git pull`) |
| Pi 패키지 | `environment.yml`의 onnxruntime 1.32.0, websockets 17.4 (아래 2절) |
| Pi 모델 | Silero VAD v6.2.3 `silero_vad.onnx` (`~/pd-dog-models`) |
| PC | Windows PC에 STT 서버와 SenseVoiceSmall 모델 ([pc/stt_server/README.md](../pc/stt_server/README.md)) |
| 네트워크 | Pi와 PC가 같은 공유기·핫스팟. 공용·학교 Wi-Fi는 기기 간 통신을 막을 수 있다 (D-018) |
| 마이크 | USB 마이크, 입 가까이(약 5cm) 단다. 원거리 인식은 검증하지 않았다 |
| SD 카드 | MP3 모듈 카드에 팀 음원 25–29, F4 안내 31–35 (아래 5절) |

## 2. Pi 설치

```bash
cd <Pi 레포 폴더> && git checkout main && git pull
conda activate pd-dog
pip install onnxruntime==1.32.0 websockets==17.4   # 이미 있으면 그대로. 환경 전체 update·--prune 금지
```
- `conda env update --prune`은 쓰지 않는다. Pi에만 따로 설치한 패키지(Vosk 등)가 지워질 수 있다.
- Silero VAD 모델 받기와 SHA256 확인: [setup.md](setup.md) 5 "Silero VAD 모델".
- 원격 인식만 쓰면 Pi에 SenseVoiceSmall 모델과 `sherpa-onnx`는 없어도 된다. `STT_BACKEND=local`로 되돌릴 때만 필요하다.

## 3. 마이크 입력 볼륨과 증폭·VAD 값

1. ALSA 입력 볼륨: [setup.md](setup.md) 2-7. `arecord -l`로 카드 번호 → `alsamixer -c <카드>`에서 Capture 볼륨 조정 → `sudo alsactl store`.
2. 앱을 멈춘다 (개발 스크립트와 마이크를 같이 못 쓴다): `sudo systemctl stop pd-dog`.
3. 장치 이름 확인: `python -m pi.scripts.voice_check --list`.
4. 레벨 확인: `python -m pi.scripts.voice_check --device <장치 이름 일부>`. 크게 말해도 클리핑이 0%(또는 거의 0)인지 본다.
   부족할 때만 `--gain N`을 올려 본다. 정상 마이크는 증폭 없이(1) 충분할 수 있다.
5. 명령 인식 확인 (PC STT 서버를 켠 뒤, `.env`를 바꾸지 않고 한 번만):
   ```bash
   STT_BACKEND=remote STT_SERVER_URL=ws://<PC주소>:6006 python -m pi.scripts.vad_check --device <장치> --asr
   ```
   명령어 몇 개와 비명령 문장·손뼉을 해 보고, 명령어는 잡히고 비명령은 명령으로 나오지 않는지 본다.
   잘 안 잡히면 `--threshold`·`--neg-threshold`·`--min-speech-ms`를 그 실행에만 바꿔 본다.
6. 정한 값을 `.env`에 쓴다 (4절). 음성은 저장되지 않는다.

| 설정 | 코드 기본값 | B 장비 (참고만) |
|---|---|---|
| ALSA 입력 볼륨 | 장비마다 | 100% |
| `MIC_GAIN` | 1 (증폭 없음) | 5 |
| `VAD_THRESHOLD` / `VAD_NEG_THRESHOLD` / `VAD_MIN_SPEECH_MS` | 0.5 / 0.35 / 250 | 0.4 / 0.3 / 150 |
| `VAD_STATE_RESET` | true | true |

## 4. PC STT 서버와 Pi `.env`

PC: [pc/stt_server/README.md](../pc/stt_server/README.md) 1–4절 (설치, `stt_server.ps1 start`, `status`로 주소 확인, 방화벽은 TCP 6006을 Pi 주소에서만 허용).
PC는 전원을 연결하고 절전을 끈다. PC가 꺼지거나 네트워크가 다르면 음성 명령이 실행되지 않는다 (Pi 모델로 자동 전환하지 않음).

Pi `.env` (값이 비어 있는 줄은 3절에서 정한 A 장비 값):
```
MIC_DEVICE=<장치 이름 일부>
MIC_GAIN=
VAD_THRESHOLD=
VAD_NEG_THRESHOLD=
VAD_MIN_SPEECH_MS=
STT_BACKEND=remote
STT_SERVER_URL=ws://<PC주소>:6006
STT_TIMEOUT_S=2.0
VOICE_COMMANDS_ENABLED=true
SLEEP_HOURS=<취침 시간대, 예: 22:00-07:00>

VOICE_GUIDE_COMMANDS_ENABLED=true
F4_GUIDE_TRACK_START=31
F4_GUIDE_TRACK_READY=32
F4_GUIDE_TRACK_PHONATE=33
F4_GUIDE_TRACK_REST=34
F4_GUIDE_TRACK_END=35
F4_GUIDE_PROMPT_S=5.0
```
- **`SLEEP_HOURS`의 22:00-07:00은 예시일 뿐 확정값이 아니다.** 비우면 "잘게"는 무시된다. 실제 시간대는 A와 정한 값을 쓴다 (`SLEEP_MARKER_IDS`는 비전 설정, 이 문서 범위 밖).
- `F4_GUIDE_PROMPT_S=5.0`: 가장 긴 안내(31번 4.49초) + 약 0.5초. 안내를 보낸 뒤 이 시간 + 1초 동안 음성 명령 입력을 버린다 (안내 음성을 명령으로 잘못 듣지 않게).
- `F4_GUIDE_REPS`·`PHONATE_S`·`REST_S`는 비우면 3회·10초·5초.
- `VOICE_COMMANDS_ENABLED=true`는 4절의 안전 조건을 팀이 확인한 뒤에 켠다 (Phase 7, [features.md](features.md)). 끄면 마이크를 열지 않는다.

적용과 로그 확인:
```bash
sudo systemctl restart pd-dog
journalctl -u pd-dog -f
```
시작 로그에서 다음을 확인한다.
- `음성 인식: remote ...` (서버 주소)
- `음성 명령 연결 켬: 출발/걷자 → walk, 멈춰/멈춰 주세요 → stop, 잘게 → 취침 선언(취침 시간대만), 도와줘 → 10초 안 두 번이면 위급 알람(...), 약 먹기 완료/약 먹기 완료요 → 복약 확인(복약 대기 중만)`
- `대시보드 발성 안내 켬` (뒤에 `MP3 번호 없음`이 붙으면 `F4_GUIDE_TRACK_*`가 비어 있음)

## 5. SD 카드 확인

MechDog MP3 모듈 카드의 `MP3/` 폴더:

| 번호 | 내용 |
|---|---|
| 16–24 | 제조사 기본곡 (그대로) |
| 25–29 | 팀 공통 음원 (25 = 박수. 26–29 용도·설정 키는 각 담당자 확정) |
| 31 / 32 / 33 / 34 / 35 | F4 시작 / 준비 / 발성 / 휴식 / 종료 (edge-tts `ko-KR-SunHiNeural`, -10%) |

F4 파일은 다시 만들지 말고 받은 파일을 복사한다 (온라인 TTS라 다시 만들면 파일이 달라진다). 복사 뒤 SHA256 확인 (PC PowerShell: `Get-FileHash <파일> -Algorithm SHA256`):

```
C9D202D9486221129A80933BF7D6BFBC3591FF5C4FD84278BD0ED051B1E44BCE  MP3/0031.mp3
56D1A55A8DB4AB30F956DA5E02D7D272E37B55AB131E9B0F341C19D52A2B20A4  MP3/0032.mp3
4B0F92D20665B49E0A71FE06BE9AFB3DF7DCDD083AEAD6370959B3EE63040A59  MP3/0033.mp3
8CCD881DB38D8E32D8066732A4C4731BA7E24C49943FB34D813D87A369854B60  MP3/0034.mp3
0441FE279CFB6010480E4AB2C00DF80CF57D41E578BB093A000D20C520C93E39  MP3/0035.mp3
8E9B5A2BB5A66E2077E35EF8B73FC55CE8FF1CDC2B9112A1797242B2A7F7235C  MP3/0025.mp3
```
- 26–29는 담당자가 바꿀 수 있어 해시를 고정하지 않는다.
- 길이(초): 31 = 4.49, 32 = 1.99, 33 = 2.51, 34 = 1.38, 35 = 4.15. 음량 -16 LUFS.
- 음원 파일은 레포에 넣지 않는다 (생성 음성의 배포 조건 미확인). 만든 과정은 F4 음원 기록 문서(별도 PR, `docs/validation/2026-12-03-f4-guide-audio-sd-card.md`).
- B 장비에서는 MP3 모듈이 인식되지 않아 **실제 재생은 아직 확인하지 못했다.** A 장비에서 처음 확인한다.

## 6. 실기기 검증 체크리스트

로봇은 받침대 위에서 시작하고, 보행 항목은 주변을 비운 바닥에서 한다. 음성 외 정지 수단(대시보드 정지, 전원)을 손에 둔다.
각 항목은 `journalctl -u pd-dog -f` 로그와 실제 동작을 같이 본다.

| # | 확인 | 기대 결과 |
|---|---|---|
| 1 | 마이크 레벨 (3절) | 말할 때 클리핑 0%, 조용할 때와 말할 때 차이가 뚜렷함 |
| 2 | "출발" / "걷자" | `walk` 전송, 대시보드 목표 박자로 보행 |
| 3 | 보행 중 "멈춰" | `stop` 전송, 보행 멈춤. 말한 뒤 멈출 때까지 시간 기록 |
| 4 | 보행 중 "멈춰 주세요" | 3과 같음 |
| 5 | "도와줘" 한 번 | 부저 `cue sos_again`, 알람 없음. 로그 `한 번 → 10초 안에 한 번 더` |
| 6 | 10초 안 "도와줘" 두 번, 또는 "도와줘 도와줘" 한 번 | 대시보드에 위급 알람 `voice` |
| 7 | 10초 넘겨 "도와줘" 두 번 | 각각 첫 번째로 처리, 알람 없음 |
| 8 | 취침 시간대 안 "잘게" | 로그 `취침 선언` |
| 9 | 취침 시간대 밖 "잘게" | 로그 `취침 시간대(SLEEP_HOURS)가 아니거나 미설정`, 동작 없음 |
| 10 | 비명령 문장 (예: "오늘 날씨 좋다", "출발할까"), 손뼉, TV 소리 | 명령으로 처리되지 않음 |
| 11 | 대시보드 F4 시작 (로봇 idle) | 31 → (32 → 33 → 대기 → 34) × 3 → 35 순서로 재생. 번호와 소리가 맞는지, 잘림·겹침 없는지 |
| 12 | F4 안내 중 안내 음성 | 안내 음성이 음성 명령으로 처리되지 않음 |
| 13 | F4 안내 중 "멈춰" | 안내 멈춤 (안내 음성 재생 중이면 입력을 버리므로 안내 사이에 말한다) |
| 14 | F4 안내 중 대시보드 멈춤 / 보행 시작 | 안내 멈춤 (`대시보드 멈춤` / `다른 동작 시작`) |
| 15 | 보행 중 F4 시작 | 시작 안 함 (`busy`) |
| 16 | PC STT 서버 끔 (`stt_server.ps1 stop`) 후 "멈춰" | 명령 실행 안 됨, 로그에 연결 실패. 앱은 계속 동작. 서버를 다시 켜면 복구 |
| 17 | 이동(방으로 보내기) 중 "출발" | 로그 `이동 중이라 보행 시작 안 함` |
| 18 | 지켜보기(방 도착 뒤 제자리 회전) 중 "출발" | 로그 `지켜보기 끝: 취소: 음성 '출발' → 보행 시작` 뒤 보행 시작, 회전이 남지 않음 |
| 19 | 복약 알림 중(로봇 눈 파랑 깜빡임) "약 먹기 완료" / "약 먹기 완료요" | 알림 끝, 로그 `복약 HH:MM 확인 (med_ack)`, 대시보드 복약 칸 `✓ 시각 음성` |
| 20 | 복약 알림이 없을 때 "약 먹기 완료" | 로그 `복약 대기 중이 아님`, 기록 없음 |
| 21 | 복약 알림 중 머리 짧은 터치 → 이어서 "약 먹기 완료" | 터치로 확인됨(`touch`), 음성은 무시 (중복 기록 없음) |
| 22 | 복약 알림 중 "약 먹기 안 했어", "약 먹었어" | 확인되지 않음 (명령 아님) |

- 기록할 것: 항목별 시도 수·성공 수, 오인식(말하지 않은 명령이 실행된 경우), "멈춰"에서 멈출 때까지 시간, 마이크 거리.
- 보행 소음 중 인식률(2–4)이 낮으면 `VOICE_COMMANDS_ENABLED`를 끄고 팀과 정한다. 안전 명령("멈춰", "도와줘")은 오인식·미인식을 확인하기 전에는 시연에 의존하지 않는다 (D-014).
- 11의 순서가 어긋나거나 안내가 겹치면 `F4_GUIDE_PROMPT_S`를 조정한다 (MP3 모듈은 재생 끝 신호가 없다).

## 7. 알려진 한계

- 원거리(30cm 넘게) 인식은 검증하지 않았다. 마이크는 입 가까이 단다.
- 지켜보기(M5) 중 "출발"은 지켜보기를 끝내고 보행한다 (D-024). 지켜보며 돈 양은 버려 다음 "방으로 보내기"는 마커를 다시 찾는다.
- "출발"이 거절돼도(이동 중, ESP32 연결 없음, 사람 인식 안 됨) 사용자에게 소리로 알리지 않는다 (보류).
- 음성 복약 확인(D-025)은 묻는 말투 "약 먹기 완료?"도 확인으로 처리한다 (STT가 물음표를 붙이지 않음, 화자 구분 없음). 시연 중 보호자 역할은 이 말을 쓰지 않는다.
- PC 서버가 멈추면 음성 명령 전체가 안 된다. 터치 SOS(F2)와 넘어짐 감지(F6)는 그대로 동작한다 (D-018).
