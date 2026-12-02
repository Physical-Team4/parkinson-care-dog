"""adapter 인터페이스. 실제 구현과 mock(mock.py)이 같은 메서드를 가진다.

services는 이 Protocol 타입만 알고, 어떤 구현이 들어오는지는 main.py가 정한다.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

import numpy as np

if TYPE_CHECKING:
    from pi.app.views.api_schemas import Op


class RemoteError(Exception):
    """Supabase 호출 실패. permanent=False면 나중에 재시도 (네트워크 끊김, 5xx, 429)."""

    def __init__(self, message: str, permanent: bool) -> None:
        super().__init__(message)
        self.permanent = permanent


class RemoteStore(Protocol):
    """Supabase (adapters/supabase_rest.py). 실패 시 RemoteError."""
    def execute(self, op: Op) -> Any: ...
    def insert_status(self, row: dict) -> None: ...
    def broadcast(self, topic: str, event: str, payload: dict) -> None: ...
    def fetch_settings(self) -> dict: ...


class CommandStore(Protocol):
    """대시보드 → 로봇 명령 (db 007 robot_commands, M6). SupabaseRest가 구현. 실패 시 RemoteError."""
    def claim_commands(self, kinds: list[str]) -> list[dict]: ...
    def finish_command(self, cmd_id: int, status: str, error: str | None = None) -> None: ...
    def fail_open_commands(self, kinds: list[str], error: str) -> None: ...
    def set_rooms(self, rooms: list[dict]) -> None: ...


class Esp32Link(Protocol):
    @property
    def connected(self) -> bool:
        """False면 포트가 끊긴 상태 (send는 버림, read는 None). 구현이 알아서 다시 연결한다."""
        ...

    def send(self, line: bytes) -> None: ...
    def read_message(self, timeout_s: float) -> dict[str, Any] | None: ...
    def close(self) -> None: ...


class Camera(Protocol):
    def capture(self) -> np.ndarray:
        """RGB 프레임 1장 (H, W, 3) uint8. 호출한 쪽은 처리 후 즉시 버린다 (저장 금지)."""
        ...

    def close(self) -> None: ...


# COCO 17 키포인트 순서 (YOLOv8-pose 출력 순서와 같음)
COCO_KEYPOINTS = (
    "nose", "left_eye", "right_eye", "left_ear", "right_ear",
    "left_shoulder", "right_shoulder", "left_elbow", "right_elbow",
    "left_wrist", "right_wrist", "left_hip", "right_hip",
    "left_knee", "right_knee", "left_ankle", "right_ankle",
)


@dataclass(frozen=True)
class PersonPose:
    """사람 1명의 pose. 좌표는 모두 **원본 프레임 기준 0~1** (해상도·letterbox와 무관).

    프레임 자체는 담지 않는다 → 이 객체는 저장·전송해도 영상이 남지 않는다.
    """
    bbox: tuple[float, float, float, float]   # x1, y1, x2, y2
    score: float                              # 사람 검출 신뢰도 0~1
    keypoints: np.ndarray                     # (17, 3) float32: x, y, conf


class PoseEstimator(Protocol):
    """카메라 프레임 → 사람별 bbox + COCO 17 키포인트 (adapters/hailo.py, mock)."""
    input_size: tuple[int, int]   # 모델 입력 (W, H)

    def infer(self, frame: np.ndarray) -> list[PersonPose]:
        """RGB (H, W, 3) uint8. 신뢰도 높은 순. 사람 없으면 빈 리스트. frame은 보관하지 않는다."""
        ...

    def close(self) -> None: ...


@dataclass(frozen=True)
class MarkerObs:
    """마커 1개 관측 (로봇 이동, docs/navigation.md). 좌표는 원본 프레임 기준 0~1."""
    marker_id: int
    corners: np.ndarray     # (4, 2) float32, 0~1 (x는 가로 비율, y는 세로 비율)
    cx: float               # 중심 x, 0~1 (0.5 = 화면 가운데)
    side_px: float          # 화면상 한 변 길이 (px) → 거리 추정용
    frame_w: int            # 원본 프레임 크기 (px)
    frame_h: int


class MarkerDetector(Protocol):
    """카메라 프레임 → ArUco 마커 (adapters/markers.py, mock)."""
    last_ms: float          # 마지막 detect() 처리 시간

    def detect(self, frame: np.ndarray) -> list[MarkerObs]:
        """RGB (H, W, 3) uint8. frame은 보관하지 않는다."""
        ...


@dataclass(frozen=True)
class Detection:
    """일반 물체 검출 1개 (COCO). bbox는 원본 프레임 기준 0~1 (x1, y1, x2, y2)."""
    class_id: int
    name: str
    score: float
    bbox: tuple[float, float, float, float]


class ObjectDetector(Protocol):
    """카메라 프레임 → COCO 물체 (adapters/hailo_detect.py, mock). 가구(침대·소파) 확인용."""

    def detect(self, frame: np.ndarray) -> list[Detection]:
        """RGB (H, W, 3) uint8. frame은 보관하지 않는다."""
        ...

    def close(self) -> None: ...


@dataclass(frozen=True)
class AudioChunk:
    """마이크 입력 한 덩어리. 메모리에서만 쓰고 파일로 저장하지 않는다 (음성 원본 저장 금지).

    F4 측정은 raw(증폭·전처리 없음), 음성 인식(VAD·STT·화자)은 speech_16k를 쓴다 (docs/decisions.md D-014 제안).
    """
    raw: np.ndarray            # 장치 샘플레이트 원본, float32 모노 -1~1. 증폭·전처리 없음
    raw_rate: int
    audio_16k: np.ndarray      # raw를 16kHz로만 바꾼 것 (증폭 없음)
    speech_16k: np.ndarray     # audio_16k × gain, -1~1로 자름 (인식 경로 입력)
    gain: float
    raw_clip_ratio: float      # 원본에서 풀스케일에 닿은 샘플 비율 (마이크 입력 자체가 너무 큼)
    gain_clip_ratio: float     # 증폭 때문에 잘린 샘플 비율
    dropped_frames: int        # 이 덩어리 바로 앞에서 버려진 원본 샘플 수 (버퍼 초과). 0이 아니면 앞 덩어리와 끊김
    overflow: bool             # 이 덩어리 앞에서 장치 입력 overflow 발생 (PortAudio가 샘플을 잃었을 수 있음)
    after_reconnect: bool      # 연결(재연결) 뒤 첫 덩어리. 앞 덩어리와 이어지지 않음
    seq: int                   # 연결마다 0부터
    t: float                   # 받은 시각 (time.monotonic 기준)

    @property
    def continuous(self) -> bool:
        """앞 덩어리와 빈틈 없이 이어지는지."""
        return not (self.dropped_frames or self.overflow or self.after_reconnect)


@dataclass
class MicStats:
    """연결 후 누적 통계. 버퍼 초과·누락 확인용."""
    chunks: int = 0
    raw_frames: int = 0             # 전달한 원본 샘플 수
    queue_dropped_frames: int = 0   # 버퍼(mic_queue_max_s) 초과로 버린 원본 샘플 수
    overflow_count: int = 0         # 장치 입력 overflow 횟수
    reconnects: int = 0             # 연결이 끊긴 뒤 다시 연 횟수
    open_failures: int = 0
    device_refreshes: int = 0       # 장치 목록 갱신(PortAudio 재초기화) 성공 횟수
    refresh_failures: int = 0


class MicrophoneError(Exception):
    """마이크를 찾지 못했거나 열 수 없음, 또는 record()가 정해진 시간 안에 다 받지 못함."""


class Microphone(Protocol):
    """마이크 입력 (adapters/microphone.py, mock.py). 원본 저장 금지."""
    sample_rate: int   # record()·*_16k 출력 샘플레이트 (16000)

    @property
    def connected(self) -> bool: ...

    def start(self) -> None:
        """스트리밍 시작. 장치가 없어도 예외 없이 connected=False로 두고 read()에서 다시 시도한다."""
        ...

    def read(self, timeout_s: float) -> AudioChunk | None:
        """다음 덩어리. 아직 없거나 끊겼으면 None."""
        ...

    def stop(self) -> None: ...
    def close(self) -> None: ...
    def stats(self) -> MicStats: ...

    def record(self, seconds: float) -> np.ndarray:
        """seconds만큼 받아 16kHz float32 모노(-1~1, **증폭 없음**)로. 스트리밍 중에는 쓰지 않는다."""
        ...


@dataclass(frozen=True)
class Recognition:
    """음성 인식 결과 한 발화. words는 (단어, 신뢰도 0~1). 음성은 담지 않는다."""
    text: str
    words: tuple[tuple[str, float], ...] = ()


class SpeechRecognizer(Protocol):
    """16kHz 모노 발화 → 텍스트 (adapters/sense_voice.py, mock.py). 발화마다 새로 인식한다."""

    def recognize(self, audio: np.ndarray) -> Recognition:
        """audio: float32 -1~1, 16kHz. 보관하지 않는다."""
        ...


class SpeechProbModel(Protocol):
    """16kHz 모노 window샘플 → 말소리 확률 0~1 (adapters/silero_vad.py, mock.py).

    호출 순서대로 이어진 소리라고 보고 앞 소리 정보(Silero는 앞 64샘플 context + 내부 state)를 들고 있다.
    소리가 끊기면(재연결·누락) 반드시 reset()한다.
    """
    window: int        # 한 번에 넣는 샘플 수 (Silero 16kHz: 512 = 32ms)
    sample_rate: int   # 16000

    def prob(self, frame: np.ndarray) -> float:
        """frame: float32 -1~1, 길이 window."""
        ...

    def reset(self) -> None: ...


class PowerMonitor(Protocol):
    """X1200 (I²C 0x36 잔량, GPIO6 전원 차단 감지). 읽기 실패·미설정이면 None."""
    def battery_pct(self) -> float | None: ...
    def power_ok(self) -> bool | None:
        """외부 전원(X1200 USB-C 충전기) 연결 여부. GPIO6 극성 미설정이면 None."""
        ...
    def charging(self) -> bool | None:
        """대시보드 pi_charging. 지금은 power_ok와 같음 (충전 상태 핀 미확정, docs/todo.md)."""
        ...
    def cpu_temp_c(self) -> float | None: ...


class HostSystem(Protocol):
    """Pi OS 자체 제어 (안전 종료)."""
    def poweroff(self) -> None: ...


class Notifier(Protocol):
    """보호자 메신저 (종류 미확정)."""
    def send(self, text: str) -> None: ...
