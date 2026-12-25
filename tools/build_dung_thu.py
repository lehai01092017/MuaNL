"""Đóng gói bản QuetCamera dùng thử (giới hạn ngày, tắt tự cập nhật).

    python tools/build_dung_thu.py --phien-ban 2.6.1 [--ngay 30] [--ra dist_dung_thu]

Làm trên bản sao trong thư mục tạm nên không đụng tới mã nguồn. Cần PyInstaller và đủ thư viện trong requirements.txt.
"""
import argparse
import hashlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def replace_once(path, old, new):
    s = path.read_text(encoding="utf-8")
    if s.count(old) != 1:
        sys.exit(f"DUNG: không thấy đúng một chỗ {old!r} trong {path.name}")
    path.write_text(s.replace(old, new), encoding="utf-8")


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--phien-ban", required=True)
    ap.add_argument("--ngay", type=int, default=30)
    ap.add_argument("--ra", default=str(ROOT / "dist_dung_thu"))
    a = ap.parse_args()
    if a.ngay < 1:
        sys.exit("--ngay phải từ 1 trở lên")
    out = Path(a.ra).resolve()
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="qc_dungthu_") as d:
        d = Path(d)
        for p in ROOT.glob("*.py"):
            shutil.copy2(p, d)
        shutil.copy2(ROOT / "QuetCamera.spec", d)
        shutil.copytree(ROOT / "data", d / "data")
        replace_once(d / "QuetCamera.py", 'APP_VERSION = "dev"', f'APP_VERSION = "{a.phien_ban} dùng thử"')
        replace_once(d / "qc_trial.py", "\nDAYS = 0\n", f"\nDAYS = {a.ngay}\n")
        subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--log-level", "WARN",
                        "QuetCamera.spec"], cwd=d, check=True)
        dst = out / f"QuetCamera_{a.phien_ban}_DungThu_{a.ngay}ngay.exe"
        shutil.copy2(d / "dist" / "QuetCamera.exe", dst)
    print(f"{dst}\n{dst.stat().st_size / 1e6:.1f} MB  sha256 {hashlib.sha256(dst.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    main()
