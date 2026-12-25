"""Chép bản QuetCamera.exe mới nhất từ repo mã nguồn sang repo công khai chỉ chứa bản phát hành.

    python tools/dang_kenh.py            kiểm tra, không đăng
    python tools/dang_kenh.py --dang     đăng lên kênh

GitHub Actions build xong thì đăng vào nhánh quet-camera-exe của repo mã nguồn (đọc được cả khi repo private).
Script lấy bản đó về, kiểm SHA-256, đổi địa chỉ tải sang kênh công khai rồi push. Chỉ dùng đăng nhập git sẵn có.
"""
import argparse
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE_BRANCH = "quet-camera-exe"
CHANNEL = "lehai01092017/QuetCamera-update"
FILES = ("QuetCamera.exe", "HUONG_DAN.txt")
RAW = "https://raw.githubusercontent.com/" + CHANNEL


def git(*args, cwd=ROOT):
    return subprocess.run(["git", *args], cwd=cwd, check=True, stdout=subprocess.PIPE).stdout


def vtuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v))) or (0,)


def current_version():
    """Số bản đang có trên kênh; None nếu kênh còn trống."""
    try:
        with urllib.request.urlopen(RAW + "/main/version.json", timeout=15) as r:
            return json.loads(r.read().decode("utf-8"))["version"]
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--dang", action="store_true", help="đăng thật (mặc định chỉ kiểm tra)")
    a = ap.parse_args()

    git("fetch", "-q", "origin", SOURCE_BRANCH)
    rev = git("rev-parse", "FETCH_HEAD").decode().strip()
    info = json.loads(git("show", f"{rev}:version.json").decode("utf-8"))
    files = {f: git("show", f"{rev}:{f}") for f in FILES}
    exe = files["QuetCamera.exe"]
    if hashlib.sha256(exe).hexdigest() != info["sha256"] or len(exe) != info["size"]:
        sys.exit("DUNG: QuetCamera.exe không khớp version.json")
    now = current_version()
    print(f"Bản build: {info['version']} | trên kênh: {now or 'chưa có'}")
    if now and vtuple(info["version"]) <= vtuple(now):
        print("Kênh đã có bản này, không cần đăng.")
        return
    if not a.dang:
        print("Kiểm tra đạt. Thêm --dang để đăng.")
        return

    with tempfile.TemporaryDirectory() as d:
        for name, data in files.items():
            (Path(d) / name).write_bytes(data)
        git("init", "-q", "-b", "main", cwd=d)
        git("config", "core.autocrlf", "false", cwd=d)
        git("config", "user.name", "QuetCamera release", cwd=d)
        git("config", "user.email", "noreply@users.noreply.github.com", cwd=d)
        git("add", *FILES, cwd=d)
        git("commit", "-qm", f"QuetCamera.exe {info['version']}", cwd=d)
        sha = git("rev-parse", "HEAD", cwd=d).decode().strip()
        info["url"] = f"{RAW}/{sha}/QuetCamera.exe"
        (Path(d) / "version.json").write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
        git("add", "version.json", cwd=d)
        git("commit", "-qm", f"version.json {info['version']}", cwd=d)
        git("push", "-q", "-f", f"https://github.com/{CHANNEL}.git", "main", cwd=d)
    print(f"Đã đăng {info['version']} lên {CHANNEL}")


if __name__ == "__main__":
    main()
