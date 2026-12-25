"""Bản dùng thử: đếm ngày, vặn đồng hồ, mất một chỗ lưu, tắt tự cập nhật."""
import os
import winreg

import pytest

import QuetCamera as Q
import qc_trial as T

T0 = 1_800_000_000.0


@pytest.fixture
def trial(monkeypatch, tmp_path):
    monkeypatch.setenv("QUETCAMERA_HOME", str(tmp_path))
    monkeypatch.setattr(T, "DAYS", 30)
    monkeypatch.setattr(T, "REG_KEY", f"Software\\QuetCamera_test_{os.getpid()}")
    yield T
    del_reg()


def del_reg():
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, f"Software\\QuetCamera_test_{os.getpid()}")
    except OSError:
        pass


def test_ban_thuong_khong_gioi_han():
    assert T.DAYS == 0
    assert T.days_left() is None


def test_dem_ngay(trial):
    assert trial.days_left(T0) == 30
    assert trial.days_left(T0 + 10 * T.DAY) == 20
    assert trial.days_left(T0 + 30 * T.DAY - 60) == 1
    assert trial.days_left(T0 + 30 * T.DAY) == 0
    assert trial.days_left(T0 + 90 * T.DAY) == 0


def test_van_lui_dong_ho(trial):
    trial.days_left(T0)
    assert trial.days_left(T0 + 31 * T.DAY) == 0
    assert trial.days_left(T0 + 1 * T.DAY) == 0


def test_mat_mot_cho_luu(trial):
    trial.days_left(T0)
    os.remove(trial._file())
    assert trial.days_left(T0 + 10 * T.DAY) == 20       # còn registry
    del_reg()
    assert trial.days_left(T0 + 12 * T.DAY) == 18       # còn file


def test_file_hong(trial):
    trial.days_left(T0)
    with open(trial._file(), "w") as f:
        f.write("hong")
    assert trial.days_left(T0 + 5 * T.DAY) == 25


def test_khong_tu_cap_nhat(trial, monkeypatch):
    monkeypatch.setattr(Q, "_fetch_version_info", lambda *a: pytest.fail("không được gọi mạng"))
    assert Q.update_cli() == 2
    assert Q.update_cli(apply=True) == 2


def test_het_han_thi_khong_chay(trial, monkeypatch):
    shown = []
    monkeypatch.setattr(Q, "show_expired", lambda: shown.append(1))
    monkeypatch.setattr(Q, "run_gui", lambda *a: pytest.fail("không được mở app"))
    monkeypatch.setattr("sys.argv", ["QuetCamera.py"])
    trial._save(1.0, 1.0)
    with pytest.raises(SystemExit) as e:
        Q.main()
    assert e.value.code == 3 and shown
