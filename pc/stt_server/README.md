# 원격 STT 서버 (Windows PC)

Pi 대신 Windows PC에서 음성 명령 인식(SenseVoiceSmall)을 돌린다. 팀원 누구의 PC에서도 같은 방법으로 실행할 수 있다.

- Pi는 마이크, VAD, 명령어 판정을 그대로 하고, VAD가 자른 발화만 이 서버로 보낸다 (`pi/app/adapters/remote_stt.py`).
- 기본값은 지금처럼 Pi에서 인식한다 (`STT_BACKEND=local`). 이 서버는 `STT_BACKEND=remote`일 때만 쓴다.
- 서버 연결이 안 되거나 응답이 늦으면 Pi는 **명령을 실행하지 않는다**. Pi 모델로 바꿔 인식하지 않는다.
- 음성은 저장하지 않는다. 서버는 발화를 메모리에서 인식한 뒤 버린다. 서버 로그에는 접속과 종료 기록(상대 주소)만 남는다.

## 1. 설치 (처음 한 번)

필요: Windows 10/11 x64, Python 3.10 이상 (pd-dog conda 환경의 python도 됨). 모든 파일은 이 폴더 안에 둔다 (`venv\`, `models\`, `logs\`는 커밋하지 않음).

```powershell
cd pc\stt_server
python -m venv venv
.\venv\Scripts\python.exe -m pip install sherpa-onnx-bin==2.0.1
```

- `sherpa-onnx-bin`(Apache-2.0)은 공식 실행 파일 묶음이다. 의존 패키지 `sherpa-onnx-core`도 함께 설치된다.
- 서버 실행 파일: `venv\Scripts\sherpa-onnx-offline-websocket-server.exe`
- Pi와 같은 버전(2.0.1)을 쓴다.

모델은 Pi와 같은 파일이다 (출처·라이선스: [docs/setup.md](../../docs/setup.md) 5).

```powershell
mkdir models; cd models
curl.exe -sSfL -O https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17.tar.bz2
(Get-FileHash sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17.tar.bz2).Hash   # 7D1EFA2138A65B0B488DF37F8B89E3D91A60676E416F515B952358D83DFD347E
tar xjf sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17.tar.bz2
del sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17.tar.bz2
(Get-FileHash sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17\model.int8.onnx).Hash   # C71F0CE00BEC95B07744E116345E33D8CBBE08CEF896382CF907BF4B51A2CD51
cd ..
```

## 2. 실행

PowerShell 창을 계속 열어 둘 필요가 없다. `start`는 창 없는 감시 루프를 띄우고 바로 끝난다.

```powershell
powershell -ExecutionPolicy Bypass -File stt_server.ps1 start    # 백그라운드 실행
powershell -ExecutionPolicy Bypass -File stt_server.ps1 status   # 상태, Pi에 넣을 주소, 방화벽·네트워크 점검 (읽기만)
powershell -ExecutionPolicy Bypass -File stt_server.ps1 stop     # 중지
powershell -ExecutionPolicy Bypass -File stt_server.ps1 run      # 창에서 바로 실행 (문제 확인용, Ctrl+C)
```

- 서버가 비정상 종료되면 감시 루프가 3초 뒤 다시 띄운다. 재시작 기록은 `logs\loop.log`에 남는다.
- 감시 루프가 도는 동안 PC가 절전에 들어가지 않도록 Windows에 요청한다 (전원 설정은 바꾸지 않음). 노트북 덮개 닫기, Windows Update 재시작은 막지 못한다.
- 인식 설정은 Pi(`pi/app/adapters/sense_voice.py`)와 같다: `--sense-voice-language=ko --sense-voice-use-itn=true --num-threads=2`. 서버의 ITN 기본값은 false라 스크립트에 명시해 두었다.
- 포트를 바꾸려면 `-Port 6007`처럼 준다. 서버 exe나 모델을 다른 곳에 두었으면 `-Exe <exe 경로> -ModelDir <모델 폴더>`를 준다.

## 3. Pi 설정

Pi `.env`에 `status`가 알려 주는 주소를 넣는다. 서버를 다른 PC로 옮기면 이 주소만 바꾼다.

```
STT_BACKEND=remote
STT_SERVER_URL=ws://192.168.0.10:6006
STT_TIMEOUT_S=2.0
```

- 한 번만 시험하려면 `.env`를 바꾸지 않고 실행할 수 있다: `STT_BACKEND=remote STT_SERVER_URL=ws://<PC주소>:6006 python -m pi.scripts.vad_check --asr`
- 원래대로 돌리려면 `STT_BACKEND=local`(또는 빈칸)로 바꾼다.
- Pi에는 `websockets==17.4`가 필요하다 (`environment.yml`). 환경 전체를 update하지 말고 `pip install websockets==17.4`만 한다.

## 4. 방화벽

Pi가 접속하려면 Windows 방화벽에서 TCP 6006 수신을 허용해야 한다.

- 이 프로그램에 맞는 규칙이 없으면 서버를 처음 실행할 때 Windows가 허용 여부를 묻는다. 여기서 허용하면 **해당 네트워크 종류에서 이 프로그램의 모든 포트(TCP·UDP), 모든 상대 주소**가 열린다. 필요한 것보다 넓다. 취소하면 차단 규칙이 생길 수 있고, 차단 규칙은 허용 규칙보다 우선한다.
- 권장: **서버를 처음 실행하기 전에** 관리자 PowerShell에서 TCP 6006만 Pi 주소에서 오는 연결로 허용하는 규칙을 만든다.
- 이미 묻는 창에서 허용했다면, Windows가 만든 규칙(이름이 `sherpa-onnx-offline-websocket-server.exe`)을 끄고 아래 규칙을 쓴다: `Get-NetFirewallRule -DisplayName "sherpa-onnx-offline-websocket-server.exe" | Disable-NetFirewallRule`

```powershell
New-NetFirewallRule -DisplayName "pd-dog STT 6006 (Pi only)" -Direction Inbound -Action Allow `
  -Protocol TCP -LocalPort 6006 -RemoteAddress <Pi IP> -Profile Private,Public `
  -Program "<이 폴더>\venv\Scripts\sherpa-onnx-offline-websocket-server.exe"
```

- 발표장처럼 Pi 주소가 바뀌면 `-RemoteAddress`를 바꾼다: `Set-NetFirewallRule -DisplayName "pd-dog STT 6006 (Pi only)" -RemoteAddress <새 Pi IP>`.
- 발표장·공용 Wi-Fi는 대부분 Public으로 잡히므로 규칙의 Profile에 Public을 넣었다. 대신 상대 주소를 Pi 하나로 제한한다.
- 쓰지 않을 때는 `Disable-NetFirewallRule -DisplayName "pd-dog STT 6006 (Pi only)"`로 끈다.

## 5. 발표·다른 장소에서 쓸 때

| 확인할 것 | 방법 |
|---|---|
| PC 주소가 바뀜 | `status`에 나온 주소로 Pi `.env`의 `STT_SERVER_URL`을 바꾼다. `ws://<PC이름>.local:6006`(mDNS)도 출력하지만 동작은 확인하지 않았다 |
| Pi와 PC가 서로 안 보임 | 공용·학교 Wi-Fi는 기기 간 통신을 막는 경우가 많다. 휴대폰 핫스팟이나 소형 공유기에 Pi와 PC를 같이 연결한다. 미리 같은 장소에서 시험한다 |
| 방화벽 | 위 4의 규칙이 켜져 있고, Pi 주소가 맞는지 확인한다 |
| 절전 | 서버 실행 중에는 절전에 들어가지 않는다. 노트북은 전원 연결, 덮개 열어 두기 |
| 서버가 안 될 때 | Pi는 명령을 실행하지 않는다. Pi `.env`를 `STT_BACKEND=local`로 바꾸고 다시 시작하면 기존 방식으로 돌아간다 |

## 6. 부팅 시 자동 실행 (아직 등록 안 함)

필요하면 작업 스케줄러에 "로그온할 때 `stt_server.ps1 loop` 실행"을 등록하면 된다 (현재 사용자 작업이라 관리자 권한 불필요). 재시작은 감시 루프가 맡는다. 아직 등록·검증하지 않았다.
