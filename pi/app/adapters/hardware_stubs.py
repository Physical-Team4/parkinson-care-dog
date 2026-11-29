"""실기기 adapter 자리. 담당자가 구현한다. 각 클래스는 base.py의 Protocol을 따른다.

구현할 때 파일을 나눠도 된다 (camera.py, microphone.py, x1200.py, hailo.py ...).
"""
from __future__ import annotations

# 카메라 → camera.py, Hailo pose → hailo.py, X1200 → x1200.py, 안전 종료 → host.py, USB 마이크 → microphone.py
