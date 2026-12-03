"""客戶報價單「數量與說明」：只出現客戶看得懂的數量，內部分級與係數不外露。"""
from casemgr.config import CONFIG_DIR, load_config
from casemgr.costing import item_descriptions

CFG = load_config(CONFIG_DIR)


def test_event_items_show_guests_not_internal_tier():
    ind = CFG.industries["活動製作"]
    values = {"guests": 420, "exec_days": 2, "need_stage": True, "need_sound": True, "need_light": False,
              "outdoor": False, "extra_halfdays": 0}
    notes = item_descriptions(ind, values, {"size": 2, "staff": 9, "equip_factor": 1})
    assert notes["stage"] == "來賓人數 420 人"
    assert notes["sound"] == "來賓人數 420 人"
    assert notes["staff_cost"] == "執行人員數 9 人、執行天數 2 日"
    text = "".join(notes.values())
    assert "規模" not in text and "係數" not in text


def test_renovation_duration_has_unit_and_no_factor():
    ind = CFG.industries["裝潢"]
    notes = item_descriptions(ind, {"demo_ping": 35, "elec_ping": 35, "wood_ping": 20, "paint_ping": 35,
                                     "total_ping": 35, "with_design": True},
                              {"grade_factor": 1, "duration_days": 40, "rush_factor": 1})
    assert notes["demo"] == "拆除坪數 35 坪"
    assert "係數" not in "".join(notes.values())
