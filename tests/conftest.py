import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
# Không bao giờ đụng vào thiết lập thật của người dùng khi chạy test
os.environ["QUETCAMERA_HOME"] = tempfile.mkdtemp(prefix="qc_test_")

# test_windows.py là script chạy trực tiếp (python tests\test_windows.py), không phải pytest
# real_cam.py chạy tay với camera thật (L4)
collect_ignore = ["test_windows.py", "real_cam.py"]
