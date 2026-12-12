"""Seed a realistic synthetic Indian Textile & Precision MSME job-work book."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from .engine import JobWorkLedgerDB, financial_year_start
from .models import BOMRecipe, JobWorkChallan, Karigar


def seed_factory_book(db_path: str | Path, reset: bool = True) -> JobWorkLedgerDB:
    p = Path(db_path)
    db = JobWorkLedgerDB(p)
    if reset:
        db.clear_all_data()

    karigars = [
        Karigar(
            id="K-01",
            legal_name="Rajeshwar Dyeing & Finishing Works",
            aliases=["Raju master", "Raju dyeing", "Rajeshwar dyeing", "Raju master dyeing wala", "Bhiwandi Raju"],
            trade_specialty="Cotton Poplin Dyeing & Stitching",
            phone="+919820112233",
            language="mr",
            pan="ABCPR4821K",  # 4th char 'P' = Individual -> 1% TDS u/s 194C
            gstin="27ABCPR4821K1Z2",  # Maharashtra (Intra-state)
            state_code="27",
            gst_registered=True,
            fy_paid_before_inr=96500.0,  # Crossing Rs 1,00,000 FY threshold on this settlement!
        ),
        Karigar(
            id="K-02",
            legal_name="Shree Ganesh Brass Machining Pvt Ltd",
            aliases=["Ganesh brass", "Ganesh lathe", "Shree Ganesh machining", "Suresh bhai brass"],
            trade_specialty="CNC Brass Valve Machining",
            phone="+919821445566",
            language="hi",
            pan="AABCS7742M",  # 4th char 'C' = Company -> 2% TDS u/s 194C
            gstin="27AABCS7742M1Z8",
            state_code="27",
            gst_registered=True,
            fy_paid_before_inr=145000.0,
        ),
        Karigar(
            id="K-03",
            legal_name="MahaLaxmi Powerloom & Stitching Unit",
            aliases=["Mahalaxmi loom", "Laxmi stitching", "Ichalkaranji loom", "Prakash bhai cotton"],
            trade_specialty="Cotton Grey Weaving & Finishing",
            phone="+919823778899",
            language="hinglish",
            pan="AADFM9103Q",  # 4th char 'F' = Firm -> 2% TDS
            gstin="27AADFM9103Q1Z1",
            state_code="27",
            gst_registered=True,
            fy_paid_before_inr=42000.0,
        ),
        Karigar(
            id="K-04",
            legal_name="Surat Zari & Embroidery Jobbers",
            aliases=["Surat zari", "Jignesh bhai surat", "Surat embroidery"],
            trade_specialty="Inter-state Zari Embroidery (Gujarat)",
            phone="+919825990011",
            language="hi",
            pan=None,  # Deliberately missing PAN -> triggers 20% TDS u/s 206AA!
            gstin="24AAHCS9912E1Z4",  # Gujarat (Inter-state -> IGST 12%)
            state_code="24",
            gst_registered=True,
            fy_paid_before_inr=112000.0,
        ),
        Karigar(
            id="K-05",
            legal_name="Naganna Raajaa Silk Industries",
            aliases=["Naganna Raajaa", "Naganna Silk Erode", "Sathyamangalam Silk", "Karunakaran Silk"],
            trade_specialty="Erode Raw Silk Reeling & Handloom Job-Work (Tamil Nadu)",
            phone="+919629588189",
            language="en",
            pan="DCRPK0145Q",  # 4th char 'P' = Individual -> 1% TDS u/s 194C
            gstin="33DCRPK0145Q1Z5",  # Tamil Nadu (State 33)
            state_code="33",
            gst_registered=True,
            fy_paid_before_inr=88000.0,  # Crosses Rs 1L FY threshold with Rs 28,047 bill!
        ),
    ]

    boms = [
        BOMRecipe(
            id="BOM-POPLIN-60",
            name="60x60 Cotton Poplin Dyed Shirt Lot",
            raw_material_name="Grey Cotton Poplin 60x60",
            raw_rate_per_kg=320.0,
            finished_item_name="Dyed Poplin Shirt Pieces",
            finished_unit="pcs",
            finished_kg_per_unit=0.80,
            raw_kg_per_unit=0.87,
            allowed_loss_pct=4.0,
            sac_code="998821",
            default_gst_rate=5.0,
            default_labour_rate=45.0,
        ),
        BOMRecipe(
            id="BOM-BRASS-VALVE",
            name="CNC Brass Valve Body 3/4 inch",
            raw_material_name="Brass Extruded Rods IS-319",
            raw_rate_per_kg=600.0,
            finished_item_name="Machined Brass Valve Bodies",
            finished_unit="kg",
            finished_kg_per_unit=1.0,
            raw_kg_per_unit=1.04,
            allowed_loss_pct=4.0,
            sac_code="998873",
            default_gst_rate=18.0,
            default_labour_rate=85.0,
        ),
        BOMRecipe(
            id="BOM-COTTON-GREY",
            name="Cotton Grey Finished Kurta Lot",
            raw_material_name="Cotton Grey Yarn & Fabric",
            raw_rate_per_kg=290.0,
            finished_item_name="Finished Cotton Grey Pieces",
            finished_unit="pcs",
            finished_kg_per_unit=0.75,
            raw_kg_per_unit=0.80,
            allowed_loss_pct=3.5,
            sac_code="998821",
            default_gst_rate=5.0,
            default_labour_rate=52.0,
        ),
        BOMRecipe(
            id="BOM-ZARI-SAREE",
            name="Zari Embroidered Festive Saree Lot",
            raw_material_name="Plain Silk-Blend Saree Base + Zari",
            raw_rate_per_kg=950.0,
            finished_item_name="Embroidered Zari Sarees",
            finished_unit="pcs",
            finished_kg_per_unit=0.62,
            raw_kg_per_unit=0.66,
            allowed_loss_pct=3.0,
            sac_code="998821",
            default_gst_rate=12.0,
            default_labour_rate=220.0,
        ),
        BOMRecipe(
            id="BOM-RAW-SILK",
            name="Erode Handloom Raw Silk Reeling (HSN 5002)",
            raw_material_name="Raw Silk Cocoon Yarn Lot",
            raw_rate_per_kg=5550.0,
            finished_item_name="Reeled Handloom Raw Silk",
            finished_unit="kg",
            finished_kg_per_unit=1.0,
            raw_kg_per_unit=1.03,
            allowed_loss_pct=3.5,
            sac_code="5002",
            default_gst_rate=0.0,  # Nil-rated handloom raw silk
            default_labour_rate=5550.0,
        ),
    ]

    today = date.today()
    challans = [
        JobWorkChallan(
            challan_no="JWC-2026-041",
            karigar_id="K-01",
            bom_id="BOM-POPLIN-60",
            lot_label="Poplin 60x60 Grey Lot 4 (Navy Dyeing)",
            issue_date=(today - timedelta(days=42)).isoformat(),
            issued_raw_kg=300.0,
        ),
        JobWorkChallan(
            challan_no="JWC-2026-044",
            karigar_id="K-02",
            bom_id="BOM-BRASS-VALVE",
            lot_label="Brass Rod Lot B-19 (3/4 inch Valve CNC)",
            issue_date=(today - timedelta(days=28)).isoformat(),
            issued_raw_kg=500.0,
        ),
        # Deliberately TWO very similar open challans for K-03 to test ambiguity asking!
        JobWorkChallan(
            challan_no="JWC-2026-047",
            karigar_id="K-03",
            bom_id="BOM-COTTON-GREY",
            lot_label="Cotton Grey Batch A (60x60 Ivory)",
            issue_date=(today - timedelta(days=35)).isoformat(),
            issued_raw_kg=240.0,
        ),
        JobWorkChallan(
            challan_no="JWC-2026-052",
            karigar_id="K-03",
            bom_id="BOM-COTTON-GREY",
            lot_label="Cotton Grey Batch B (40x40 Ivory)",
            issue_date=(today - timedelta(days=19)).isoformat(),
            issued_raw_kg=220.0,
        ),
        # Deliberately 352 days old -> 13 days left before GST Section 143 breach!
        JobWorkChallan(
            challan_no="JWC-2025-039",
            karigar_id="K-04",
            bom_id="BOM-ZARI-SAREE",
            lot_label="Surat Zari Festive Lot Z-09 (Maroon)",
            issue_date=(today - timedelta(days=352)).isoformat(),
            issued_raw_kg=132.0,
        ),
        # Deliberately 382 days old -> GST Section 143 BREACHED (>365 days -> deemed supply!)
        JobWorkChallan(
            challan_no="JWC-2025-011",
            karigar_id="K-04",
            bom_id="BOM-ZARI-SAREE",
            lot_label="Surat Zari Bridal Lot Z-02 (Gold)",
            issue_date=(today - timedelta(days=382)).isoformat(),
            issued_raw_kg=99.0,
        ),
        # Matched to real-world internet handwritten Erode raw-silk invoice (5.053 kg returned)
        JobWorkChallan(
            challan_no="JWC-2026-061",
            karigar_id="K-05",
            bom_id="BOM-RAW-SILK",
            lot_label="Erode Raw Silk Handloom Lot S-152 (HSN 5002)",
            issue_date=(today - timedelta(days=21)).isoformat(),
            issued_raw_kg=5.20,
        ),
    ]

    for k in karigars:
        k.fy_start_year = financial_year_start(today)
        db.upsert_karigar(k)
    for b in boms:
        db.upsert_bom(b)
    for c in challans:
        db.upsert_challan(c)
    return db
