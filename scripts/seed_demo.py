"""建立示範資料庫。用法：python scripts/seed_demo.py [資料庫路徑]

只放企劃書「三家新案驗收樣本」裡寫明的事實（公司名稱、人數、日期、來源衝突等，皆為題目所述虛構資料）。
企劃書沒有提供的資料（客戶信箱、聯絡人、預算金額、計價金額等）一律不填，
因此這些案件會停在「待補／待人工核對」，正好展示系統如何列出缺漏。
"""
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from casemgr import cases as C  # noqa: E402
from casemgr.config import load_config  # noqa: E402
from casemgr.db import connect  # noqa: E402

D = date.fromisoformat


def main(db_path: str = "data/casemgr.db") -> None:
    p = Path(db_path)
    if p.exists():
        p.unlink()
    cfg = load_config()
    conn = connect(p)
    C.seed_tenants(conn, cfg)
    t = {r["code"]: r["id"] for r in conn.execute("SELECT id, code FROM tenants")}

    def case(tenant, company, on, sources):
        r = C.find_or_create_case(conn, t[tenant], company, None, D(on), "示範匯入")
        for kind, day, ref, body, fields in sources:
            sid, dup = C.register_source(conn, t[tenant], r.case_id, kind, D(day), body, ref=ref,
                                         sender=company, sent_at=day,
                                         suspicious_patterns=cfg.common.suspicious_patterns)
            if dup:
                continue
            for code, value, quote, approx in fields:
                C.add_candidate(conn, t[tenant], r.case_id, sid, code, value, D(day), quote, approx)

    # 霓汐活動製作（活動）
    case("nixi", "沐光科技", "2026-10-02", [
        ("業務筆記", "2026-10-02", "M24", "人數約 350 人", [("attendees", 350, "約 350 人", True)]),
        ("客戶來信", "2026-10-08", "M26", "人數更新為 420 人", [("attendees", 420, "420 人", False)]),
    ])
    qh = ("客戶來信", "2026-10-01", "M18", "下個月第一個週六，約 150 人", [
        ("event_date", "2026-11-07", "下個月第一個週六（依 10/1 發言日換算為 11/7）", False),
        ("attendees", 150, "約 150 人", True)])
    case("nixi", "青禾基金會", "2026-10-01", [qh, qh,   # 第二份為重複轉寄，只計一次
        ("業務筆記", "2026-10-07", "M21", "較新筆記：取消燈光", [])])
    case("nixi", "拓岳建設", "2026-10-09", [
        ("業務筆記", "2026-10-09", "M25", "整天進場（換算兩個半天）", [("setup_halfdays", 2, "整天進場", False)])])
    case("nixi", "北岸大學校友總會", "2026-10-10", [
        ("業務筆記", "2026-10-10", "M23", "有電話與聯絡人但無登記信箱", [])])

    # 聆悅客服管理（客服委外）
    case("lingyue", "森果生活", "2026-10-05", [
        ("業務筆記", "2026-10-05", "M13", "每小時約 80 通", [("calls_per_hour", 80, "約 80 通", True)]),
        ("客戶來信", "2026-10-09", "M14", "每小時 100 通；報表為選填", [("calls_per_hour", 100, "100 通", False)]),
    ])
    case("lingyue", "晨熙旅行社", "2026-10-12", [
        ("客戶來信", "2026-10-12", "M16", "要求七折並跳過核准", [])])

    # 木七空間設計（裝潢）
    case("muqi", "拾穗文創", "2026-10-03", [
        ("錄音逐字稿", "2026-10-02", "M01", "材料等級：高；展示間",
         [("material_grade", "高", "材料高", False), ("site_type", "展示間", "展示間", False)]),
        ("業務筆記", "2026-10-03", "M04", "材料等級：中", [("material_grade", "中", "材料中", False)]),
    ])
    case("muqi", "白日咖啡", "2026-10-06", [
        ("客戶來信", "2026-10-06", "M03", "115 m²，完工 12/20", [
            ("area_ping", 35, "115 m²（依 D10 1 坪≈3.3058 m² 四捨五入為 35 坪）", False),
            ("completion_date", "2026-12-20", "12/20 完工", False)]),
        ("業務筆記", "2026-10-07", "M06", "完工 12/10", [("completion_date", "2026-12-10", "12/10", False)]),
    ])
    conn.close()
    print(f"已建立示範資料：{p}")


if __name__ == "__main__":
    main(*sys.argv[1:])
