"""L1: tính đường truyền + HDD lưu trữ (ngày/tháng, RAID)."""
import pytest

import qc_storage as S


def test_gb_per_day_known_value():
    # 4 Mbps x 24h = 4e6/8*86400 = 43,2 GB/ngày
    assert S.gb_per_day(4) == pytest.approx(43.2)
    assert S.gb_per_day(4, hours=12, activity=50) == pytest.approx(10.8)


def test_estimate_bitrate_codec_fps():
    assert S.estimate_bitrate("2MP 1080p (1920x1080)") == 4.0
    assert S.estimate_bitrate("2MP 1080p (1920x1080)", "H.265") == pytest.approx(2.2)
    assert S.estimate_bitrate("2MP 1080p (1920x1080)", fps=12.5) < 4.0 * 0.6       # fps không tỉ lệ thẳng nhưng giảm
    with pytest.raises(ValueError):
        S.estimate_bitrate("10x10")


@pytest.mark.parametrize("level,n,usable", [("Không RAID", 3, 24), ("RAID 1", 2, 8), ("RAID 1", 3, None),
                                            ("RAID 5", 4, 24), ("RAID 5", 2, None), ("RAID 6", 6, 32),
                                            ("RAID 10", 4, 16), ("RAID 10", 5, None)])
def test_raid_usable(level, n, usable):
    assert S.raid_usable(n, 8, level) == usable


def test_disks_needed_respects_raid_rules():
    assert S.disks_needed(20, 8, "Không RAID") == 3
    assert S.disks_needed(20, 8, "RAID 5") == 4        # 3 ổ dùng được
    assert S.disks_needed(20, 8, "RAID 6") == 5
    assert S.disks_needed(20, 8, "RAID 10") == 6       # số ổ chẵn
    assert S.disks_needed(100, 8, "RAID 5", max_bays=8) is None


def test_calc_32_cams_30_days_raid5():
    groups = [{"name": "Ngoài trời", "count": 16, "bitrate": 4, "hours": 24, "activity": 100},
              {"name": "Hành lang", "count": 16, "resolution": "2MP 1080p (1920x1080)", "codec": "H.265",
               "fps": 25, "quality": "Trung bình", "hours": 24, "activity": 50}]
    r = S.calc(groups, days=30, raid="RAID 5", hdd_tb=8, reserve=10)
    assert r["cameras"] == 32
    assert r["mbps"] == pytest.approx(16 * 4 + 16 * 2.2)
    day = 16 * 43.2 + 16 * S.gb_per_day(2.2, 24, 50)
    assert r["gb_day"] == pytest.approx(day)
    assert r["tb_month"] == pytest.approx(day * 30 / 1000)
    assert r["need_tb"] == pytest.approx(day * 30 / 1000 * 1.1 / 0.93)
    assert r["usable_tb"] >= r["need_tb"] and S.raid_usable(r["disks"] - 1, 8, "RAID 5") < r["need_tb"]
    assert r["raid_loss_tb"] == 8                                       # RAID 5 mất 1 ổ
    assert r["days_fit"] >= 30
    assert r["rows"][1]["estimated"] and not r["rows"][0]["estimated"]
    assert "1 Gbps" in r["switch"]


def test_days_for_existing_disks():
    g = [{"count": 10, "bitrate": 4}]
    d = S.days_for_disks(g, "Không RAID", 4, 2)
    assert d == pytest.approx(8 * 0.93 / 1.1 * 1000 / 432)


def test_format_vn():
    assert S.fmt_size(812.5) == "812,5 GB" and S.fmt_size(3250) == "3,25 TB"
