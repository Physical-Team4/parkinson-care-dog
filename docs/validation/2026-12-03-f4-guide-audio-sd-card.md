# F4 발성 훈련 안내 음원 제작·SD 카드 구성 기록

- 작업일: 2026-12-03 (시각은 KST)
- 목적: F4 안내형([D-016](../decisions.md))에 필요한 안내 MP3 5개를 만들고, MechDog MP3 모듈 SD 카드에 팀 공통 음원과 겹치지 않는 번호로 넣는다
- 기준 코드: main `a0419d9` (`pi/app/services/voice/f4_guide.py`, `pi/app/controllers/voice_guide_controller.py`, `esp32/drivers/mp3.py`)
- 변경 범위: 기능 코드·ESP32 펌웨어 코드·`.env`·`.env.example`은 바꾸지 않았다. 이 문서만 추가한다.
- **음원 파일은 레포에 넣지 않는다**: edge-tts로 만든 음성의 배포·이용 조건이 명확하지 않다 (2절). 만드는 방법과 재현 절차만 남긴다 (3절).

**결론:** 안내 음원 5개를 만들어 SD 카드 `MP3/0031.mp3`–`0035.mp3`에 넣었고, 카드 전체 19개 파일의 SHA256이 기록과 일치했다.
**실제 MP3 모듈 재생과 F4 전체 안내 흐름은 아직 검증하지 못했다(미검증).** 재생 시험 중 MP3 모듈이 인식되지 않는 문제가 생겼고 해결 전이다 (7절).

## 1. 기존 코드에서 확인한 것

| 항목 | 내용 |
|---|---|
| 안내 순서 | 시작 → [준비 → 발성 → 발성 대기 → 쉬기] × `F4_GUIDE_REPS` → 마지막 쉬기 대신 종료 (`f4_guide.py` `_plan()`) |
| 문구 | `f4_guide.py`의 `F4GuideConfig` 주석에 적힌 5개 문구를 그대로 사용 (4절) |
| 트랙 번호 위치 | Pi `.env`의 `F4_GUIDE_TRACK_START/READY/PHONATE/REST/END`. 비어 있으면 안내가 시작되지 않음 (`no_sound`). READY만 선택 |
| ESP32 | Pi `sound`(`track`)를 받은 번호 그대로 `drivers/mp3.py` `play(track)`로 재생. ESP32 `config.py`에는 F4 번호가 없음 |
| `F4_GUIDE_PROMPT_S` | 안내 5개에 공통으로 쓰는 "안내 음성 길이". 다음 단계까지의 대기와 마이크 무시 구간(+ `mic_guard_tail_s` 1.0초)에 함께 쓰임. 기본 5.0 |

## 2. TTS 엔진·음성 선정

| 후보 | 장점 | 확인한 제약 | 판단 |
|---|---|---|---|
| Google Cloud TTS (ko-KR Neural2·WaveNet) | 정식 API, SSML·속도 조절 | 결제 계정 필요, 무료 한도는 이번에 확인하지 못함 | 보류 |
| MeloTTS (로컬) | MIT 라이선스, 오프라인 | 한국어 음질·속도 인자 미확인, 설치가 무거움 | 보류 |
| **edge-tts** (Microsoft Edge 읽기 음성) | 설치 간단, 자연스러운 음성, `--rate` 속도 조절 | 생성 음원의 이용 조건이 명시되지 않음 (아래) | **채택 (팀 내부 시연용)** |

- 비교 샘플: 같은 문구("발성 훈련을 시작합니다. 편하게 앉아 주세요."), 속도 -10%로 5종을 만들어 직접 들어 보고 골랐다.
  - 한국어 전용: `ko-KR-SunHiNeural`(여), `ko-KR-InJoonNeural`(남)
  - 다국어(한국어 읽기): `en-US-AvaMultilingualNeural`(여), `en-US-EmmaMultilingualNeural`(여), `ko-KR-HyunsuMultilingualNeural`(남)
- **선정: `ko-KR-SunHiNeural`, 말하기 속도 `-10%`** (고령자가 듣기 편하도록 기본보다 조금 느리게, 차분한 안내).
- edge-tts 이용 조건 (확인한 범위):
  - 도구 자체는 `LGPL-3.0-only AND MIT` (패키지 메타데이터). 코드에 대한 라이선스이며 음성·생성 음원에 대한 권리는 아니다.
  - edge-tts는 Edge 읽기 서비스를 비공식으로 호출한다. 생성 음원 이용 조건을 명시한 Microsoft 공식 문서는 찾지 못했다. Microsoft 일반 이용 약관은 서비스를 개인적·비상업적 용도로 규정한다.
  - 생성 음원의 상업적 이용 권리가 명시된 것은 유료 Azure Speech(Product Terms)다.
  - → 팀 시연용 SD 카드에만 넣고, **레포·외부 배포는 하지 않는다.** 외부 배포나 상업적 이용이 필요해지면 정식 API로 다시 만든다.

## 3. 생성·변환 방법 (재현 절차)

도구: edge-tts 7.4.2 (`uvx edge-tts`로 실행, 설치 없이), FFmpeg 9.1 (Windows: `winget install Gyan.FFmpeg`, 사용자 범위 설치), mutagen (`uvx --from mutagen mutagen-inspect`로 형식 확인).

1. 음성 생성 (edge-tts 원본: MPEG-2 Layer 3, 24 kHz, 모노, 48 kbps)

   ```bash
   uvx edge-tts --voice ko-KR-SunHiNeural --rate=-10% --text "발성 훈련을 시작합니다. 편하게 앉아 주세요." --write-media raw/0031_start.mp3
   ```

2. 앞뒤 무음 정리 + 음량 맞추기(loudnorm 2-pass) + 형식 변환. 1차로 측정값을 얻고, 2차에서 그 값을 넣어 변환한다.

   ```bash
   TRIM="silenceremove=start_periods=1:start_threshold=-50dB:start_silence=0.08,areverse,silenceremove=start_periods=1:start_threshold=-50dB:start_silence=0.20,areverse"
   LN="I=-16:TP=-1.5:LRA=11"
   # 1차: 측정 (JSON의 input_i, input_tp, input_lra, input_thresh, target_offset을 읽는다)
   ffmpeg -hide_banner -nostats -i raw/0031_start.mp3 -af "$TRIM,loudnorm=$LN:print_format=json" -f null -
   # 2차: 측정값을 넣어 변환 → 44.1 kHz, 모노, 128 kbps CBR, 태그 제거
   ffmpeg -i raw/0031_start.mp3 \
     -af "$TRIM,loudnorm=$LN:measured_I=<input_i>:measured_TP=<input_tp>:measured_LRA=<input_lra>:measured_thresh=<input_thresh>:offset=<target_offset>:linear=true,aresample=44100" \
     -ac 1 -ar 44100 -c:a libmp3lame -b:a 128k -map_metadata -1 final/0031_start.mp3
   ```

   - 무음 정리: -50 dB 아래를 무음으로 보고, 앞은 0.08초·뒤는 0.20초만 남긴다 (발음 시작·끝이 잘리지 않게 여유를 둠). 문장 사이 쉼은 그대로 둔다.
   - 음량: 통합 음량 -16 LUFS, 최대 -1.5 dBTP.
   - 형식은 이미 재생이 확인된 박수 `esp32/sounds/0025.mp3`(MPEG-1 Layer 3, 44.1 kHz, 모노, 약 128 kbps CBR)에 맞췄다.

3. 5개 모두 같은 설정으로 만든다 (4절 문구). 결과 확인: `mutagen-inspect`(형식·길이), `ffmpeg -af ebur128=peak=true`(음량), `ffmpeg -af silencedetect=n=-50dB:d=0.05`(앞뒤 무음과 발화 구간).

- 참고: edge-tts는 온라인 서비스라 같은 명령이어도 시점에 따라 결과 파일(해시)이 달라질 수 있다. 팀 카드끼리 같은 파일을 쓰려면 다시 만들지 말고 이미 만든 파일을 복사해 6절 해시로 확인한다.

## 4. 최종 음원

| 트랙 | 문구 | `.env` 키 | 길이 | 음량 | 최대 레벨 |
|---|---|---|---|---|---|
| 31 | 발성 훈련을 시작합니다. 편하게 앉아 주세요. | `F4_GUIDE_TRACK_START` | **4.49초** | -16.1 LUFS | -2.9 dBFS |
| 32 | 숨을 크게 들이쉬세요. | `F4_GUIDE_TRACK_READY` | 1.99초 | -16.4 LUFS | -4.0 dBFS |
| 33 | '아' 소리를 크고 길게 내 주세요. | `F4_GUIDE_TRACK_PHONATE` | 2.51초 | -16.4 LUFS | -3.8 dBFS |
| 34 | 잠시 쉬세요. | `F4_GUIDE_TRACK_REST` | 1.38초 | -16.4 LUFS | -4.5 dBFS |
| 35 | 발성 훈련을 마칩니다. 수고하셨습니다. | `F4_GUIDE_TRACK_END` | 4.15초 | -15.8 LUFS | -3.0 dBFS |

- 형식: 5개 모두 MPEG-1 Layer 3, 44,100 Hz, 모노, 128 kbps CBR (mutagen).
- 음량 차이: -16 LUFS 기준 ±0.3 LU 안. 최대 레벨은 모두 -1.5 dBFS 아래.
- 무음 정리 결과: edge-tts 원본은 앞 약 0.23초, 뒤 약 0.7–1.0초가 무음이었다. 정리 후 앞 약 0.08초, 뒤 약 0.2초.
- 발화가 잘리지 않았는지 무음 구간으로 비교: 트랙 31 발화 구간 원본 4.197초 → 최종 4.201초, 트랙 34 원본 1.097초 → 최종 1.098초 (문장 사이 쉼 약 1.1초도 유지).

### `F4_GUIDE_PROMPT_S` = 5.0 (기본값 유지)

- 가장 긴 안내(트랙 31)가 4.49초 → 약 0.5초 여유를 더해 5.0초. 기본값과 같다.
- 마이크 무시 구간은 5.0 + 1.0(`mic_guard_tail_s`) = 6.0초.
- 값 하나를 5개에 공통으로 써서, 짧은 "숨을 크게 들이쉬세요"(1.99초) 뒤에도 5초를 기다린다 (들이쉬는 시간으로 둠).
- MP3 모듈이 재생 명령을 받고 소리를 내기까지의 지연은 측정하지 못했다 (7절). 실기기에서 안내 끝이 다음 안내와 겹치면 5.5로 올리는 것을 검토한다.

## 5. 트랙 번호 배정과 충돌 해결

1. 처음에는 레포 기록(제조사 기본곡 16–24, 박수 25)을 피해 26–30번에 넣었다.
2. 이후 팀 메신저로 공유된 팀 공통 음원 0025–0029(박수·경보음·로봇 종료 안내·복약 알림 등)를 확인했다. 26–29번이 겹친다.
3. 팀 음원 번호는 그대로 두고, **F4 안내를 31–35번으로 옮겼다.** SD 카드의 파일은 내용(해시)으로 이번에 넣은 F4 파일인지 확인한 뒤 이름만 바꿨다 (해시 변화 없음).
4. 30번은 팀 음원 추가 여유분으로 비워 둔다.

| 번호 | 내용 | 설정 |
|---|---|---|
| 16–24 | 제조사 기본곡 (카드 원본) | 사용 안 함 |
| 25 | 박수 (F3 박자음). 레포 `esp32/sounds/0025.mp3`와 SHA256 같음 | `MP3_TRACK_BEAT = 25` (main) |
| 26–29 | 팀 공통 음원 | **2026-12-03 A 확정**: 26 경보음 `MP3_TRACK_ALARM`, 27 복약 안내 `MP3_TRACK_MEDICATION`, 28 "충전해 주세요" `MP3_TRACK_PI_LOW`, 29 "로봇을 끕니다" `MP3_TRACK_SHUTDOWN` (esp32/config.py) |
| 30 | 비움 | – |
| 31–35 | F4 안내 (4절) | `F4_GUIDE_TRACK_*` (8절, 아직 미반영) |

- main `esp32/config.py`의 다른 `MP3_TRACK_*`(ALARM·MEDICATION·PI_LOW·SHUTDOWN·SOS_AGAIN)는 모두 None이라 31–35와 겹치는 설정은 없다.

## 6. SD 카드 구성과 무결성

카드: 120 MB, FAT, MBR. 최상위에 `MP3/` 폴더(대문자)와 Windows가 만든 `System Volume Information`만 있다. 작업 전 카드에는 제조사 곡 16–24만 있었다 (1–15, 25 이후 없음).

최종 `MP3/` 폴더 (19개). 작업 전 백업과 비교해 제조사 곡 9개는 변경 없음, 추가 10개는 원본 파일과 SHA256 일치 (불일치 0).

| 파일 | 크기 (bytes) | SHA256 |
|---|---|---|
| `0016街舞.mp3` | 1,634,265 | `9ee390c60d32e88ab916e1e069d07547e4d491a3aba89b531e2c0f1469a48172` |
| `0017江南Style.mp3` | 1,132,713 | `53a605100a0266a601fbab22b5a2746be5fae68f01fbc44aafca28c97d80b075` |
| `0018小苹果.mp3` | 3,157,727 | `73eff1496d5139e53f434766fd7d775dca0e5a2cf80a44da55c5b4b250884ad1` |
| `0019la song.mp3` | 2,292,553 | `794a1573a3c4a3a008a3b4c3e426a9aab83f16ad7f20c2392fe7cdacdab8f5b8` |
| `0020倍儿爽.mp3` | 2,540,215 | `1955e46246e09cfe3d00ace151a5917a13f625932003f4c361c336fe4ec72ce9` |
| `0021fantastic baby.mp3` | 2,062,527 | `8f98584efd84fd75801e251642ed55824d04aec03b8d13f3260f27fe39302abb` |
| `0022超级冠军.mp3` | 2,651,013 | `3a8a8d8a6ae615886a930be9a93d3c8119006fbd4c6b6abe87f935ab34bedea7` |
| `0023青春手册.mp3` | 1,971,127 | `cf68ca2cae3cbfa31c4467f53740c72bc1eeb64f147a0fef85cc7521a0ff3bec` |
| `0024爱出发.mp3` | 2,658,536 | `eac2a4c6f81cffeb8fa003270914b044120a134d305d2b032d6504b5bc7f685f` |
| `0025.mp3` | 10,443 | `8e9b5a2bb5a66e2077e35ef8b73fc55ce8ff1cdc2b9112a1797242b2a7f7235c` |
| `0026.mp3` | 54,747 | `776aa22c9e4bdb78e69361bf01d5f8eac5b244c0f7a1b18be24abfc7b74c11f3` |
| `0027.mp3` | 30,923 | `843bf5a27b125d88209a1279bbb68d6e702efa4e51d14c69bcc8fa26a2f82596` |
| `0028.mp3` | 55,165 | `167f4400a4bbe6c1eae8d6858470b3408c813621b207e66357720900e5e86af3` |
| `0029.mp3` | 26,326 | `39247570037a4482be90ec9a0c5eb430da3049bc66e252e6f0e14a635b133dc5` |
| `0031.mp3` | 72,351 | `c9d202d9486221129a80933bf7d6bfbc3591ff5c4fd84278bd0ed051b1e44bce` |
| `0032.mp3` | 32,226 | `56d1a55a8db4ab30f956da5e02d7d272e37b55ab131e9b0f341c19d52a2b20a4` |
| `0033.mp3` | 40,586 | `4b0f92d20665b49e0a71fe06be9afb3df7dcdd083aead6370959b3ee63040a59` |
| `0034.mp3` | 22,613 | `8ccd881db38d8e32d8066732a4c4731ba7e24c49943fb34d813d87a369854b60` |
| `0035.mp3` | 66,917 | `0441fe279cfb6010480e4ab2c00df80cf57d41e578bb093a000d20c520c93e39` |

- 팀 공통 음원 25–29: 5개 모두 MPEG-1 Layer 3, 44.1 kHz, 모노, 약 128 kbps CBR. 길이 0.26 / 3.03 / 1.54 / 3.06 / 1.25초. 받은 파일 중 `0028 2.mp3`·`0029 2.mp3`는 카드에 넣을 때 `0028.mp3`·`0029.mp3`로 이름만 바꿨다.
- 카드 안 파일 저장 순서는 16–24, 31–35, 25–29다 (복사한 순서). Hiwonder 문서는 파일명 번호로 재생한다고 하지만, 복사 순서로 번호를 매기는 MP3 칩도 있다. 재생 시험에서 번호와 실제 소리가 맞는지 확인해야 한다 (7절).

### 다른 카드에 같은 구성 만들기

1. MechDog 전원을 끄고 MP3 모듈에서 microSD 카드를 빼서 PC에 연결한다 ([mechdog-rhythm.md](../mechdog-rhythm.md) 3절).
   - Windows가 드라이브 문자를 주지 않을 수 있다. 이때는 디스크 관리나 PowerShell(`Get-Partition … | Get-Volume`의 `Path`)로 볼륨 경로를 찾는다.
2. 카드 전체를 PC로 먼저 백업하고 SHA256 목록을 남긴다.
3. `MP3/` 폴더(카드에 있는 이름 그대로)를 확인하고, 넣을 번호(25–29, 31–35)에 이미 파일이 있는지 본다. 있으면 멈추고 팀에 확인한다.
4. 팀 공통 음원 25–29와 F4 음원 31–35를 **숫자만 있는 이름**(`0025.mp3` 형식)으로 `MP3/`에 복사한다. 기존 파일은 지우거나 이름을 바꾸지 않는다. F4 파일은 생성자에게 받은 파일을 그대로 쓴다 (다시 만들면 해시가 달라질 수 있음).
   - 번호 순서대로 재생되는지 아직 모르므로, 가능하면 25, 26, … 35 순서로 복사한다.
5. 위 표의 SHA256과 비교해 모두 같은지 확인한다. Windows 예: `Get-FileHash <파일> -Algorithm SHA256`.
6. 안전하게 꺼내기 → MechDog 전원이 꺼진 상태에서 카드를 다시 꽂는다. macOS에서 복사했다면 `._0031.mp3` 같은 숨김 파일이 트랙으로 잡힐 수 있으니 지운다.

## 7. 미검증·미해결

| 항목 | 상태 |
|---|---|
| MP3 모듈에서 25–29, 31–35 실제 재생 (번호 일치·음량·발음·지연·잘림) | **미검증** |
| 대시보드 F4 시작 → 안내 전체 흐름 (간격, `voice` 상태, 멈춤) | **미검증** |
| `F4_GUIDE_PROMPT_S` 5.0이 실제 재생 시간에 맞는지 | **미검증** (재생 지연 미측정) |
| MP3 모듈 미인식 | **미해결** (아래) |

MP3 미인식 (같은 날 재생 시험 중, 원인 미확정):
- ESP32를 main `a0419d9` 모듈형 펌웨어로 올린 뒤(레포 코드 그대로 업로드, 코드 변경 없음) Pi에서 `sound` 25를 보냈더니 `ack ok:false, err "no mp3"` → 부팅 때 `drivers/mp3.py`가 버스 2·1 모두에서 모듈을 찾지 못함.
- MechDog 전원·USB를 완전히 뺐다 연결한 뒤에는 ToF 초기화가 실패했고, `drivers/vl53l1x.py` `find()`가 다음 후보인 버스 2를 `scan()`하다가 멈춰 메인 루프가 시작되지 않았다 (status 없음, ack 없음).
- REPL에서 버스 2(`I2C(1, scl=13, sda=19)`) 선 레벨을 입력으로 읽으면 **SCL·SDA 모두 계속 LOW**, `MP3(IIC(2)).volume()`은 `ETIMEDOUT`. 같은 날 앞서(펌웨어 업로드 전)는 같은 직접 호출이 성공했다.
- 추정: MP3 모듈 전원 또는 포트 1 커넥터 접촉 문제 (SD 카드를 빼고 다시 꽂은 뒤 발생). 확인 전이다.

## 8. F4 `.env` 설정 예정값 (아직 반영하지 않음)

재생 검증이 끝난 뒤 Pi `.env`에 넣을 값. `.env.example`은 바꾸지 않는다.

```dotenv
VOICE_GUIDE_COMMANDS_ENABLED=true
F4_GUIDE_TRACK_START=31
F4_GUIDE_TRACK_READY=32
F4_GUIDE_TRACK_PHONATE=33
F4_GUIDE_TRACK_REST=34
F4_GUIDE_TRACK_END=35
F4_GUIDE_PROMPT_S=5.0
```

`F4_GUIDE_REPS`·`F4_GUIDE_PHONATE_S`·`F4_GUIDE_REST_S`는 비워 두어 기본값(3회, 10초, 5초)을 쓴다.

## 9. 다음 단계

1. MP3 모듈 연결 확인 → 버스 2 선 레벨 HIGH 확인 → 정식 `sound`로 25–29, 31–35 한 트랙씩 재생 (번호 일치·음량·발음·지연·잘림).
2. Pi `.env`에 8절 값 반영 → 대시보드 F4 시작으로 전체 안내 흐름 확인 (공유 Supabase에 명령·상태 기록이 남음).
3. 결과에 따라 `F4_GUIDE_PROMPT_S` 조정, [todo.md](../todo.md)의 "F4 안내 MP3 문구·번호" 항목 갱신.
4. 26–29번 용도와 `MP3_TRACK_*` 설정 키는 각 담당자가 확정.


## 추가: 실기기 재생 확인 (2026-12-03, A)
- A 장비 SD 카드(`MP3/`, 숫자만 있는 이름으로 다시 넣음)에서 `MP3(IIC(2)).play(n)`으로 25 → 26 → 27 → 28 → 29 → 31을 차례로 재생: 박수·경보음·복약 안내·충전 안내·종료 안내·훈련 시작 안내가 **번호대로** 나왔다 (복사 순서가 아니라 파일 이름 번호로 재생).
- 반영: `esp32/config.py` `MP3_TRACK_ALARM/MEDICATION/PI_LOW/SHUTDOWN` = 26/27/28/29, Pi `F4_GUIDE_TRACK_*` 기본값 31~35 (`.env`로 바꿀 수 있고 0이면 끔). 32~35는 개별 재생은 안 했고 F4 안내 시험에서 확인.
- `MP3_TRACK_SOS_AGAIN`("한 번 더 말씀해 주세요")은 파일이 없어 그대로 부저.
