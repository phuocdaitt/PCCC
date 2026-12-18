"""TDD Regression Suite for 10 PCCC QA Bugs (qa_feedback_v3: T1-T10).

Inherits directly from unittest.TestCase and uses explicit typing imports
for full Python 3.12 CI/CD compatibility.
Run:
  PYTHONPATH=backend PYTHONIOENCODING=utf-8 python -m unittest backend/tests/test_qa_feedback_v3.py -v
"""
import asyncio
import gzip
import io
import json
from pathlib import Path
import re
import sys
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple, Union
import unicodedata
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_operations_40 as operations
from test_operations_40 import main, png

from docx import Document as WordDocument
from fastapi.testclient import TestClient

from app import appraisal_basis
from app.db import AsyncSessionLocal
from app.doc_extract import convert_tcvn3_to_unicode
from app.docx_report import generate_pccc_report
from app.models import ExtractedProjectInfo
from app import ocr_vision
from app.routers.reports import _export_conclusions
from app.rules_engine import evaluate_appraisal
from app.services import rag_service, session_service


KHO_THOI_LAI_PROJECT: Dict[str, Any] = {
    "name": "Kho chứa lúa gạo – nông sản Thới Lai",
    "location": "Thới Lai, TP. Cần Thơ",
    "type": "Nhà kho",
    "floors": 1,
    "basements": 0,
    "height": 13.5,
    "pcccHeight": 0,
    "floorArea": 1015,
    "totalFloorArea": 1015,
    "volume": 11930,
    "hazardClass": "C",
    "warehouseGoodsType": "grain_agri",
    "storageRackHeight": 0,
}

KHO_THOI_LAI_QUERY: str = (
    "Kho chứa lúa gạo – nông sản 35 m x 29 m tại Thới Lai, TP. Cần Thơ: "
    "01 tầng, khung thép mái tôn, diện tích sàn 1.015 m², cao đến đỉnh mái 13,5 m, "
    "khối tích 11.930 m³, hàng lúa gạo đóng bao (hạng nguy hiểm cháy C), không xếp kệ cao. "
    "Công trình có thuộc diện thẩm định thiết kế PCCC không? Cần bố trí những hệ thống gì?"
)


def _make_fake_session(project_dict: Dict[str, Any]) -> Any:
    """Create a lightweight ChatSession-compatible object for direct RAG testing."""
    return SimpleNamespace(
        id="session_qa_v3_test",
        project_data=SimpleNamespace(to_dict=lambda: dict(project_dict)),
        checklist=None,
    )


def _find_forbidden_keys_recursive(obj: Any, forbidden: Tuple[str, ...], path: str = "$") -> List[str]:
    """Recursively locate any forbidden JSON Schema keys (e.g. additionalProperties, default)."""
    hits: List[str] = []
    if isinstance(obj, dict):
        for key, value in obj.items():
            current = f"{path}.{key}"
            if key in forbidden:
                hits.append(current)
            hits.extend(_find_forbidden_keys_recursive(value, forbidden, current))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            hits.extend(_find_forbidden_keys_recursive(item, forbidden, f"{path}[{idx}]"))
    return hits


def _extract_obligation_status(entry: Any) -> Optional[str]:
    """Normalize statutoryObligations entry whether represented as dict or str."""
    if isinstance(entry, str):
        return entry
    if isinstance(entry, dict):
        if "status" in entry:
            return str(entry["status"])
        if "required" in entry:
            return "required" if entry["required"] else "not_required"
    return None


class QAFeedbackV3Tests(unittest.TestCase):
    """Acceptance tests T1-T10 locking all 10 PCCC QA feedback v3 bugs."""

    setUpClass = classmethod(operations.Operations40.setUpClass.__func__)
    tearDownClass = classmethod(operations.Operations40.tearDownClass.__func__)
    setUp = operations.Operations40.setUp
    session = operations.Operations40.session

    def tearDown(self) -> None:
        rag_service.rag_query_cache.clear()

    # ------------------------------------------------------------------
    # T1 (Bug 1): Chat RAG deterministic & hybrid reply for Kho Thới Lai
    # ------------------------------------------------------------------
    def test_T01_warehouse_thoi_lai_rag_reply(self) -> None:
        """T1: Kho lúa gạo Thới Lai (không xếp kệ cao) trả lời đúng thẩm định, Phụ lục I/II/VII, không gán kệ cao / TCVN 14496."""
        rag_service.rag_query_cache.clear()
        fake_session = _make_fake_session({})

        async def _run() -> Dict[str, Any]:
            async with AsyncSessionLocal() as db:
                with patch.object(rag_service, "_ask_gemini_theory", new=AsyncMock(return_value=None)):
                    return await rag_service.generate_hybrid_rag_reply(
                        db,
                        fake_session,
                        KHO_THOI_LAI_QUERY,
                        is_general_theory=True,
                    )

        result = asyncio.run(_run())
        reply: str = str(result.get("reply") or "")
        reply_lower: str = reply.lower()
        citations: List[Dict[str, Any]] = list(result.get("citations") or [])

        # 1. Must conclude NOT subject to design appraisal under Phụ lục III NĐ 347/2026 mục 10
        self.assertRegex(
            reply_lower,
            r"(không thuộc diện|chưa đạt ngưỡng|dưới ngưỡng)[^\n.]{0,120}(thẩm định|danh mục)",
            f"Reply must explicitly conclude NOT subject to design appraisal:\n{reply}",
        )
        self.assertTrue(
            "347/2026" in reply_lower and ("mục 10" in reply_lower or "phụ lục iii" in reply_lower),
            f"Reply must cite Phụ lục III NĐ 347/2026 mục 10:\n{reply}",
        )

        # 2. Must mention Phụ lục I, II, VII of NĐ 105/2025
        self.assertIn("105/2025", reply_lower, f"Reply must mention NĐ 105/2025:\n{reply}")
        for appendix_pattern in (r"phụ lục\s+i\b", r"phụ lục\s+ii\b", r"phụ lục\s+vii\b"):
            self.assertRegex(
                reply_lower,
                appendix_pattern,
                f"Reply must mention {appendix_pattern} of NĐ 105/2025:\n{reply}",
            )

        # 3. Must mention auto fire alarm & hydrant required, and Sprinkler NOT required
        self.assertIn("báo cháy tự động", reply_lower, f"Reply must mention báo cháy tự động:\n{reply}")
        self.assertRegex(
            reply_lower,
            r"họng nước",
            f"Reply must mention họng nước chữa cháy:\n{reply}",
        )
        self.assertRegex(
            reply_lower,
            r"(sprinkler[^\n.]{0,120}(không bắt buộc|chưa bắt buộc|chưa thuộc diện)|"
            r"(không bắt buộc|chưa bắt buộc|chưa thuộc diện)[^\n.]{0,120}sprinkler)",
            f"Reply must state Sprinkler is NOT required:\n{reply}",
        )

        # 4. Must NOT classify as high-rack warehouse or mandate TCVN 14496:2025
        self.assertNotIn(
            "kho xếp giá đỡ kệ cao",
            reply_lower,
            f"Reply must NOT classify as 'kho xếp giá đỡ kệ cao':\n{reply}",
        )
        citation_codes = [str(c.get("code") or "").lower() for c in citations]
        self.assertFalse(
            any("14496" in code for code in citation_codes),
            f"Citations must NOT include TCVN 14496:2025 for non-high-rack warehouse: {citation_codes}",
        )
        self.assertFalse(
            bool(re.search(r"(?:bắt buộc|căn cứ áp dụng|áp dụng)[^\n.]{0,80}14496:2025", reply_lower))
            and not bool(re.search(r"không[^\n.]{0,40}14496:2025", reply_lower)),
            f"Reply must NOT mandate TCVN 14496:2025:\n{reply}",
        )

    # ------------------------------------------------------------------
    # T2 (Bug 2): Clean qc_tc_bundle.json.gz & safe convert_tcvn3_to_unicode
    # ------------------------------------------------------------------
    def test_T02_bundle_encoding_and_tcvn3_guard(self) -> None:
        """T2: Bundle sạch lỗi font TCVN3, không dính bảng doc_13, NFC sạch doc_5 mục 2.2.8, convert_tcvn3 không phá Unicode sạch."""
        bundle_path = Path(__file__).resolve().parents[1] / "app" / "qc_tc_bundle.json.gz"
        with gzip.open(bundle_path, "rb") as fh:
            bundle: Dict[str, str] = json.loads(fh.read().decode("utf-8"))

        # 1. Zero TCVN3 mojibake tokens across all bundled docs
        mojibake_ci = ("liệt kờ", "cụng trỡnh", "chỏy")
        for doc_id, content in bundle.items():
            lower_content = content.lower()
            for token in mojibake_ci:
                self.assertNotIn(
                    token,
                    lower_content,
                    f"Found TCVN3 mojibake token '{token}' in bundled doc '{doc_id}'",
                )
            self.assertNotIn(
                "PHềNG",
                content,
                f"Found TCVN3 mojibake token 'PHềNG' in bundled doc '{doc_id}'",
            )

        # 2. Zero glued table chains in doc_13 (TCVN 7336:2021)
        doc_13 = bundle.get("doc_13", "")
        self.assertTrue(doc_13, "doc_13 (TCVN 7336:2021) must exist in qc_tc_bundle.json.gz")
        self.assertNotIn("NướcDung dịch", doc_13, "doc_13 contains glued header chain 'NướcDung dịch'")
        self.assertNotIn("10,080,040", doc_13, "doc_13 contains glued numeric table row '10,080,040'")

        # 3. Clean NFC text for clause 2.2.8 in doc_5 (QCVN 02:2020/BCA)
        doc_5 = bundle.get("doc_5", "")
        self.assertTrue(doc_5, "doc_5 (QCVN 02:2020/BCA) must exist in qc_tc_bundle.json.gz")
        self.assertIn("2.2.8", doc_5, "doc_5 must contain clause 2.2.8")
        idx_228 = doc_5.find("2.2.8")
        snippet_228 = doc_5[idx_228 : idx_228 + 600]
        self.assertEqual(
            unicodedata.normalize("NFC", snippet_228),
            snippet_228,
            "doc_5 clause 2.2.8 must be normalized to clean Unicode NFC",
        )
        for broken in ("d ự phòng", "ph ải", "su ất", "v ận hành"):
            self.assertNotIn(
                broken,
                snippet_228.lower(),
                f"doc_5 clause 2.2.8 still has broken intra-word space '{broken}'",
            )
        self.assertIn("máy bơm dự phòng", snippet_228.lower())

        # 4. convert_tcvn3_to_unicode must NOT corrupt clean Unicode with uppercase Ê/Ì/È/Đ
        clean_samples: List[str] = [
            "TIÊU CHUẨN QUỐC GIA CHỐNG SÉT CÔNG TRÌNH",
            "TIÊU CHUẨN QUỐC GIA ĐỀ XUẤT THIẾT KẾ ĐIỀU KIỆN CHỐNG SÉT CÔNG TRÌNH BÌNH ĐỊNH",
        ]
        for sample in clean_samples:
            self.assertEqual(
                convert_tcvn3_to_unicode(sample),
                sample,
                f"convert_tcvn3_to_unicode corrupted clean Unicode string: {sample}",
            )

    # ------------------------------------------------------------------
    # T3 (Bug 3): Rules Engine & Chat Summary for Kho Thới Lai
    # ------------------------------------------------------------------
    def test_T03_kho_thoi_lai_rules_and_summary(self) -> None:
        """T3: Rules Engine chấm đúng Kho Thới Lai, đủ 4 statutoryObligations, không rớt mục trong chat summary."""
        res: Dict[str, Any] = evaluate_appraisal(KHO_THOI_LAI_PROJECT)
        basis: Dict[str, Any] = res["appraisalBasis"]
        checklist: List[Dict[str, Any]] = res["checklist"]
        by_stt: Dict[int, Dict[str, Any]] = {int(item["stt"]): item for item in checklist}

        # 1. Under threshold mục 10 -> not subject to design appraisal
        self.assertFalse(res["isSubjectToAppraisal"], "Kho Thới Lai must NOT be subject to design appraisal")
        self.assertEqual(basis["status"], "not_required")

        # 2. statutoryObligations must have all 4 keys with expected statuses
        obligations = basis.get("statutoryObligations")
        self.assertIsInstance(
            obligations,
            dict,
            "appraisalBasis['statutoryObligations'] must be present as a dict",
        )
        expected_keys = ("designAppraisal", "fireManagement", "fireHazardFacility", "compulsoryInsurance")
        for key in expected_keys:
            self.assertIn(key, obligations, f"Missing statutoryObligations key '{key}'")
        self.assertEqual(_extract_obligation_status(obligations["designAppraisal"]), "not_required")
        self.assertEqual(_extract_obligation_status(obligations["fireManagement"]), "required")
        self.assertEqual(_extract_obligation_status(obligations["fireHazardFacility"]), "required")
        self.assertEqual(_extract_obligation_status(obligations["compulsoryInsurance"]), "required")

        # 3. Sprinkler (stt==12) -> "Không bắt buộc" (NOT "Không đạt")
        self.assertEqual(by_stt[12]["result"], "Không bắt buộc", f"Unexpected Sprinkler item: {by_stt[12]}")

        # 4. Staircase (stt==5) -> "Không bắt buộc" (1-story, no basement)
        self.assertEqual(by_stt[5]["result"], "Không bắt buộc", f"Unexpected Staircase item: {by_stt[5]}")

        # 5. Fire wall (stt==4) must NOT demand separating "khu vực ở"
        self.assertNotIn(
            "khu vực ở",
            str(by_stt[4]["note"]).lower(),
            f"Standalone warehouse stt==4 must NOT reference 'khu vực ở': {by_stt[4]['note']}",
        )

        # 6. Missing fire rating / no drawing items (stt==2, 9, 11) must NOT be graded "Không đạt"
        allowed_missing_statuses = (
            "Cần bổ sung hồ sơ",
            "Bắt buộc trang bị",
            "Bắt buộc trang bị / Cần kiểm tra bản vẽ",
        )
        for stt in (2, 9, 11):
            self.assertNotEqual(
                by_stt[stt]["result"],
                "Không đạt",
                f"stt=={stt} with missing drawing/declaration must NOT be graded 'Không đạt': {by_stt[stt]}",
            )
            self.assertIn(
                by_stt[stt]["result"],
                allowed_missing_statuses,
                f"stt=={stt} should use missing-doc/mandatory-equip status, got '{by_stt[stt]['result']}'",
            )

        # 7. Items 14, 15, 16 -> "Bắt buộc thực hiện"
        for stt in (14, 15, 16):
            self.assertEqual(
                by_stt[stt]["result"],
                "Bắt buộc thực hiện",
                f"stt=={stt} must be 'Bắt buộc thực hiện', got '{by_stt[stt]['result']}'",
            )

        # 8. Item 17 -> "Lưu ý vận hành" (NEVER "Đạt")
        self.assertEqual(by_stt[17]["result"], "Lưu ý vận hành", f"stt==17 must be 'Lưu ý vận hành': {by_stt[17]}")

        # 9. Session summary counts must sum EXACTLY to len(checklist[1:])
        formatter = getattr(session_service, "format_appraisal_chat_summary", None) or session_service._build_appraisal_chat_message
        chat_summary: str = formatter(KHO_THOI_LAI_PROJECT, res)
        summary_lines = [line for line in chat_summary.splitlines() if "Tổng hợp:" in line]
        self.assertTrue(summary_lines, f"Could not find 'Tổng hợp:' line in summary:\n{chat_summary}")
        counts = [int(m) for m in re.findall(r"(\d+)\s+hạng mục", summary_lines[0])]
        self.assertTrue(counts, f"Could not parse item counts from line: {summary_lines[0]}")
        self.assertEqual(
            sum(counts),
            len(checklist[1:]),
            f"Summary counts {counts} (sum={sum(counts)}) must equal len(checklist[1:])={len(checklist[1:])}. Line: {summary_lines[0]}",
        )

    # ------------------------------------------------------------------
    # T4 (Bug 4): Word Report A4 Page Size, Parity & Section IV References
    # ------------------------------------------------------------------
    def test_T04_docx_report_a4_parity_and_section_iv(self) -> None:
        """T4: Báo cáo Word đúng khổ A4 (210x297mm), đồng nhất bảng checklist & mục 17, Mục IV có danh mục căn cứ thực tế."""
        res: Dict[str, Any] = evaluate_appraisal(KHO_THOI_LAI_PROJECT)
        conclusions: Dict[str, Any] = _export_conclusions(
            KHO_THOI_LAI_PROJECT,
            res["warnings"],
            res["appraisalBasis"],
        )
        docx_bytes: bytes = generate_pccc_report(KHO_THOI_LAI_PROJECT, res["checklist"], conclusions)
        doc = WordDocument(io.BytesIO(docx_bytes))

        # 1. A4 page dimensions (~210mm x 297mm within 1mm tolerance)
        self.assertGreaterEqual(len(doc.sections), 1)
        for sec in doc.sections:
            width_mm = sec.page_width.mm
            height_mm = sec.page_height.mm
            self.assertAlmostEqual(width_mm, 210.0, delta=1.0, msg=f"Word width must be A4 (210mm), got {width_mm:.2f}mm")
            self.assertAlmostEqual(height_mm, 297.0, delta=1.0, msg=f"Word height must be A4 (297mm), got {height_mm:.2f}mm")

        # 2. Checklist table parity with payload (same row count & statuses; item 17 == "Lưu ý vận hành")
        self.assertGreaterEqual(len(doc.tables), 2, "Word report must contain input table and checklist table")
        checklist_table = doc.tables[1]
        data_rows = checklist_table.rows[1:]  # exclude header row
        self.assertEqual(
            len(data_rows),
            len(res["checklist"]),
            f"Word checklist rows ({len(data_rows)}) must match payload ({len(res['checklist'])})",
        )
        item17_status: Optional[str] = None
        for row, expected_item in zip(data_rows, res["checklist"]):
            stt_text = row.cells[0].text.strip()
            status_text = row.cells[4].text.strip()
            self.assertEqual(stt_text, str(expected_item["stt"]))
            self.assertEqual(status_text, expected_item["result"])
            if str(expected_item["stt"]) == "17":
                item17_status = status_text
        self.assertEqual(item17_status, "Lưu ý vận hành", f"Item 17 in Word must be 'Lưu ý vận hành', got '{item17_status}'")

        # 3. Section IV must list actual legal document references (not empty!)
        paragraphs = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
        sec4_idx = next((i for i, text in enumerate(paragraphs) if text.startswith("IV.")), None)
        self.assertIsNotNone(sec4_idx, "Section IV heading missing from Word report")
        sec4_body_lines: List[str] = []
        for text in paragraphs[sec4_idx + 1 :]:
            if "ĐƠN VỊ TƯ VẤN" in text.upper():
                break
            sec4_body_lines.append(text)
        sec4_text = "\n".join(sec4_body_lines)
        legal_refs_found = [
            ref for ref in ("347/2026", "105/2025", "QCVN 06", "QCVN 10") if ref.lower() in sec4_text.lower()
        ]
        self.assertGreaterEqual(
            len(legal_refs_found),
            2,
            f"Section IV must list actual applied legal references, got:\n{sec4_text}",
        )

    # ------------------------------------------------------------------
    # T5 (Bug 5): Nhà xưởng hạng C (1 tầng, cao 8m, 2.100m², 16.800m³)
    # ------------------------------------------------------------------
    def test_T05_factory_grade_c_hydrant_note(self) -> None:
        """T5: Nhà xưởng hạng C cao 8m mục 11 không được in '(> 12m)' và phải trích đúng QCVN 10:2025 Bảng B.1."""
        factory_project: Dict[str, Any] = {
            "name": "Nhà xưởng sản xuất hạng C",
            "type": "Nhà máy, nhà xưởng sản xuất",
            "industrialSubtype": "other",
            "floors": 1,
            "basements": 0,
            "height": 8,
            "pcccHeight": 0,
            "floorArea": 2100,
            "totalFloorArea": 2100,
            "volume": 16800,
            "hazardClass": "C",
        }
        res = evaluate_appraisal(factory_project)
        by_stt: Dict[int, Dict[str, Any]] = {int(item["stt"]): item for item in res["checklist"]}
        note_11: str = str(by_stt[11]["note"])

        self.assertNotIn("(> 12m)", note_11, f"stt==11 note falsely states '(> 12m)' for 8m factory: {note_11}")
        self.assertNotIn("> 12m", note_11, f"stt==11 note falsely mentions '> 12m' for 8m factory: {note_11}")
        self.assertIn("QCVN 10:2025", note_11, f"stt==11 note must cite QCVN 10:2025: {note_11}")
        self.assertRegex(
            note_11,
            r"Bảng\s*B\.1",
            f"stt==11 note must cite Bảng B.1 accurately: {note_11}",
        )

    # ------------------------------------------------------------------
    # T6 (Bug 6): Karaoke 5 tầng (volume=None/0) & Consistent Thresholds
    # ------------------------------------------------------------------
    def test_T06_karaoke_blank_volume_and_consistent_thresholds(self) -> None:
        """T6: Karaoke bỏ trống khối tích không bịa '1.800 m³' hay '(>= 5.000 m³)'; ngưỡng thống nhất 4 tầng / 1.000 m²."""
        for blank_vol in (None, 0):
            karaoke_project: Dict[str, Any] = {
                "name": "Cơ sở Karaoke 5 tầng",
                "type": "Cơ sở kinh doanh Karaoke, Vũ trường",
                "floors": 5,
                "basements": 0,
                "pcccHeight": 18,
                "floorArea": 100,
                "totalFloorArea": 500,
                "fireRating": "Bậc III",
                "volume": blank_vol,
            }
            res = evaluate_appraisal(karaoke_project)
            for item in res["checklist"]:
                note = str(item.get("note") or "")
                self.assertNotIn(
                    "1.800 m³",
                    note,
                    f"stt=={item['stt']} fabricated volume '1.800 m³' when volume={blank_vol!r}: {note}",
                )
                self.assertNotIn(
                    "(>= 5.000 m³)",
                    note,
                    f"stt=={item['stt']} printed '(>= 5.000 m³)' when volume={blank_vol!r}: {note}",
                )

        # Single source of truth threshold summary for karaoke_entertainment
        threshold_fn = getattr(appraisal_basis, "get_appraisal_threshold_summary", None)
        self.assertIsNotNone(
            threshold_fn,
            "app.appraisal_basis.get_appraisal_threshold_summary must be implemented",
        )
        karaoke_summary: str = str(threshold_fn("karaoke_entertainment"))
        self.assertIn("4 tầng", karaoke_summary)
        self.assertIn("1.000 m²", karaoke_summary)
        self.assertNotIn("3 tầng", karaoke_summary)
        self.assertNotIn("500 m²", karaoke_summary)

        # RAG building guidance must match 4 tầng / 1.000 m² (NOT 3 tầng / 500 m²)
        guidance_lines = rag_service._get_building_type_pccc_guidance(
            {"type": "Cơ sở kinh doanh Karaoke, Vũ trường"},
            "",
        )
        guidance_text = "\n".join(guidance_lines)
        self.assertIn("4 tầng", guidance_text, f"Karaoke guidance must state '4 tầng':\n{guidance_text}")
        self.assertIn("1.000 m²", guidance_text, f"Karaoke guidance must state '1.000 m²':\n{guidance_text}")
        self.assertNotIn("3 tầng", guidance_text, f"Karaoke guidance still has stale '3 tầng':\n{guidance_text}")
        self.assertNotIn("500 m²", guidance_text, f"Karaoke guidance still has stale '500 m²':\n{guidance_text}")

    # ------------------------------------------------------------------
    # T7 (Bug 7): Nhà ở kết hợp kinh doanh 4 tầng, 14m, 400m², 1.400m³
    # ------------------------------------------------------------------
    def test_T07_shophouse_4_floors_rules(self) -> None:
        """T7: Nhà ở riêng lẻ kết hợp kinh doanh 4 tầng (50% KD) không đòi Bậc II, không bắt buộc họng nước & Sprinkler."""
        base_shophouse: Dict[str, Any] = {
            "name": "Nhà ở kết hợp kinh doanh 4 tầng",
            "type": "Nhà ở riêng lẻ kết hợp kinh doanh",
            "floors": 4,
            "basements": 0,
            "pcccHeight": 14,
            "floorArea": 100,
            "totalFloorArea": 400,
            "volume": 1400,
            "commercialAreaRatio": 50,
            "fireRating": "Bậc III",
        }
        res = evaluate_appraisal(base_shophouse)
        by_stt: Dict[int, Dict[str, Any]] = {int(item["stt"]): item for item in res["checklist"]}

        # 1. Must NOT demand Bậc II; Bậc III is acceptable (not "Không đạt")
        self.assertNotIn(
            "tối thiểu đạt bậc ii",
            str(by_stt[2]["note"]).lower(),
            f"Shophouse 4 floors 14m 1.400m³ must NOT demand Bậc II: {by_stt[2]}",
        )
        self.assertNotEqual(by_stt[2]["result"], "Không đạt", f"Bậc III must be accepted: {by_stt[2]}")
        self.assertEqual(by_stt[2]["result"], "Đạt", f"Bậc III should be graded 'Đạt': {by_stt[2]}")

        # 2. Indoor hydrant (stt==11) -> "Không bắt buộc"
        self.assertEqual(by_stt[11]["result"], "Không bắt buộc", f"Shophouse stt==11 must be 'Không bắt buộc': {by_stt[11]}")

        # 3. Sprinkler (stt==12) -> "Không bắt buộc"
        self.assertEqual(by_stt[12]["result"], "Không bắt buộc", f"Shophouse stt==12 must be 'Không bắt buộc': {by_stt[12]}")

    # ------------------------------------------------------------------
    # T8 (Bug 8): CORS header preserved on unhandled 500 responses
    # ------------------------------------------------------------------
    def test_T08_cors_header_on_unhandled_500(self) -> None:
        """T8: Phản hồi lỗi 500 chưa xử lý vẫn phải đính kèm Access-Control-Allow-Origin cho Origin hợp lệ."""
        allowed_origin = "http://localhost:5173"
        sid = self.session(reviewed=False)
        with TestClient(main.app, raise_server_exceptions=False) as no_raise_client:
            with patch(
                "app.routers.chat.generate_hybrid_rag_reply",
                new=AsyncMock(side_effect=RuntimeError("Simulated unhandled server failure")),
            ):
                resp = no_raise_client.post(
                    "/api/chat",
                    headers={**self.staffa, "Origin": allowed_origin},
                    json={"sessionId": sid, "messageText": "Quy định QCVN 02:2020 về bơm chữa cháy?"},
                )

        self.assertEqual(resp.status_code, 500, f"Expected HTTP 500, got {resp.status_code}: {resp.text}")
        self.assertEqual(
            resp.headers.get("access-control-allow-origin"),
            allowed_origin,
            f"Unhandled 500 response is missing CORS header! Headers: {dict(resp.headers)}",
        )

    # ------------------------------------------------------------------
    # T9 (Bug 9): QCVN 02-2020 backup pump query with active Shophouse session
    # ------------------------------------------------------------------
    def test_T09_qcvn02_backup_pump_rag_reply(self) -> None:
        """T9: Hỏi QCVN 02-2020 bơm dự phòng không dính Shophouse, trích đúng 2.2.8, không dính quy hoạch đô thị, không lặp Phụ lục B."""
        rag_service.rag_query_cache.clear()
        fake_session = _make_fake_session({
            "type": "Nhà ở riêng lẻ kết hợp kinh doanh",
            "floors": 4,
            "totalFloorArea": 400,
        })
        query = "Theo QCVN 02-2020 thì máy bơm chữa cháy dự phòng được quy định thế nào? Trích điều khoản."

        async def _run() -> Dict[str, Any]:
            async with AsyncSessionLocal() as db:
                with patch.object(rag_service, "_ask_gemini_theory", new=AsyncMock(return_value=None)):
                    return await rag_service.generate_hybrid_rag_reply(
                        db,
                        fake_session,
                        query,
                        is_general_theory=True,
                    )

        result = asyncio.run(_run())
        reply: str = str(result.get("reply") or "")
        reply_lower: str = reply.lower()

        # 1. Must NOT inject unrelated active session building type
        self.assertNotIn("shophouse", reply_lower, f"QCVN 02-2020 reply leaked 'Shophouse':\n{reply}")
        self.assertNotIn(
            "nhà ở riêng lẻ kết hợp",
            reply_lower,
            f"QCVN 02-2020 reply leaked active session type 'Nhà ở riêng lẻ kết hợp':\n{reply}",
        )

        # 2. Must cite clause 2.2.8 and actual backup pump rules
        self.assertIn("2.2.8", reply, f"Reply must cite clause 2.2.8:\n{reply}")
        self.assertTrue(
            ("một đến ba" in reply_lower or "1 đến 3" in reply_lower)
            and ("bốn máy" in reply_lower or "4 máy" in reply_lower or "02 máy bơm dự phòng" in reply_lower),
            f"Reply must contain QCVN 02:2020 clause 2.2.8 backup pump provisions:\n{reply}",
        )

        # 3. Must NOT paste unrelated Điều 5 NĐ 105 (quy hoạch đô thị)
        self.assertNotIn(
            "quy hoạch đô thị",
            reply_lower,
            f"Reply leaked unrelated 'quy hoạch đô thị' from NĐ 105 Điều 5:\n{reply}",
        )

        # 4. Must NOT repeat "Phụ lục B" twice
        self.assertLessEqual(
            reply_lower.count("phụ lục b"),
            1,
            f"Reply repeated 'Phụ lục B' multiple times:\n{reply}",
        )

    # ------------------------------------------------------------------
    # T10 (Bug 10): OCR Schema Sanitization & Upload File Deduplication
    # ------------------------------------------------------------------
    def test_T10_ocr_schema_sanitization_and_file_dedup(self) -> None:
        """T10: Schema OCR Gemini loại sạch additionalProperties/default đệ quy và endpoint OCR khử trùng lặp files+file."""
        # Part A: Schema sanitization helper & actual config passed to generate_content_with_retry
        sanitize_fn = getattr(ocr_vision, "sanitize_gemini_schema", None)
        self.assertIsNotNone(
            sanitize_fn,
            "app.ocr_vision.sanitize_gemini_schema must be implemented",
        )
        sanitized_schema = sanitize_fn(ExtractedProjectInfo.model_json_schema())
        self.assertIsInstance(sanitized_schema, dict)
        forbidden_hits = _find_forbidden_keys_recursive(sanitized_schema, ("additionalProperties", "default"))
        self.assertEqual(
            forbidden_hits,
            [],
            f"Sanitized OCR schema still contains forbidden Gemini mldev keys: {forbidden_hits}",
        )

        captured_config: Dict[str, Any] = {}

        async def _fake_generate(*args: Any, **kwargs: Any) -> Any:
            captured_config["config"] = kwargs.get("config")
            return SimpleNamespace(text='{"name": "Kho mẫu", "components": []}')

        with patch.object(ocr_vision, "generate_content_with_retry", new=AsyncMock(side_effect=_fake_generate)):
            asyncio.run(ocr_vision._call_vision_model([png()]))

        cfg = captured_config.get("config")
        self.assertIsNotNone(cfg, "_call_vision_model must pass GenerateContentConfig to generate_content_with_retry")
        schema_sent = getattr(cfg, "response_schema", None) or getattr(cfg, "response_json_schema", None)
        self.assertIsInstance(
            schema_sent,
            dict,
            f"_call_vision_model must pass a sanitized schema dict (not raw Pydantic class), got {type(schema_sent)}",
        )
        sent_forbidden = _find_forbidden_keys_recursive(schema_sent, ("additionalProperties", "default"))
        self.assertEqual(
            sent_forbidden,
            [],
            f"response_schema sent to Gemini still contains forbidden keys: {sent_forbidden}",
        )

        # Part B: OCR upload deduplication when both `files` and `file` submit identical content/filename
        img_bytes = png()
        single_mock = AsyncMock(return_value={"name": "Bản vẽ test", "floors": 1, "totalFloorArea": 200})
        multi_mock = AsyncMock(return_value={"name": "Bản vẽ test", "floors": 1, "totalFloorArea": 200})

        with (
            patch.object(main, "extract_project_data_from_drawing", new=single_mock),
            patch.object(main, "extract_project_data_from_multiple_drawings", new=multi_mock),
        ):
            resp = self.client.post(
                "/api/ocr/extract-drawing",
                headers=self.staffa,
                files=[
                    ("files", ("blueprint_page1.png", img_bytes, "image/png")),
                    ("file", ("blueprint_page1.png", img_bytes, "image/png")),
                ],
            )

        self.assertEqual(resp.status_code, 200, f"OCR endpoint failed: {resp.status_code} {resp.text}")
        self.assertEqual(
            single_mock.await_count,
            1,
            f"Identical 'files' + 'file' must deduplicate to 1 file (single OCR call), got single={single_mock.await_count}, multi={multi_mock.await_count}",
        )
        self.assertEqual(
            multi_mock.await_count,
            0,
            f"Multi-drawing OCR must NOT be called for duplicated single upload, got multi={multi_mock.await_count}",
        )

    # ------------------------------------------------------------------
    # T11 (Live QA Fix): Missing PDF rasterizer backend returns 503, not 502
    # ------------------------------------------------------------------
    def test_T11_ocr_missing_pdf_backend_raises_503_not_502(self) -> None:
        """T11: Khi thiếu cả pypdfium2 lẫn Poppler/pdftoppm, /api/ocr/extract-drawing trả HTTP 503 chẩn đoán rõ."""
        from reportlab.lib.pagesizes import A4
        from reportlab.pdfgen import canvas

        buf = io.BytesIO()
        c = canvas.Canvas(buf, pagesize=A4)
        c.drawString(50, 750, "Test PDF 1 page")
        c.showPage()
        c.save()
        pdf_bytes = buf.getvalue()

        with (
            patch.dict(sys.modules, {"pypdfium2": None}),
            patch("pdf2image.convert_from_path", side_effect=FileNotFoundError("pdftoppm not found")),
        ):
            resp = self.client.post(
                "/api/ocr/extract-drawing",
                headers=self.staffa,
                files=[("files", ("test_missing_rasterizer.pdf", pdf_bytes, "application/pdf"))],
            )

        self.assertEqual(resp.status_code, 503, f"Expected HTTP 503, got {resp.status_code}: {resp.text}")
        detail = str(resp.json().get("detail") or "")
        self.assertIn("pypdfium2", detail, f"Error detail should mention pypdfium2/PDF diagnostic: {detail}")

    # ------------------------------------------------------------------
    # T12 (Live QA Fix): Preposition 'cho' must NOT trigger 'Chợ' market guidance
    # ------------------------------------------------------------------
    def test_T12_rag_preposition_cho_not_misclassified_as_market(self) -> None:
        """T12: Giới từ 'cho' không bị nhận nhầm thành 'Chợ' trong RAG; ngược lại 'Chợ truyền thống' vẫn khớp."""
        query_with_cho = "Trích quy định về cường độ phun cho nhà kho trong TCVN 7336:2021 và TCVN 9385:2012"
        guidance_multi = rag_service._get_building_type_pccc_guidance({}, query_with_cho)
        joined_multi = "\n".join(guidance_multi)
        self.assertNotIn(
            "Chợ, Trung tâm thương mại",
            joined_multi,
            f"Preposition 'cho' wrongly triggered Market/Mall guidance:\n{joined_multi}",
        )

        # Single non-standard query containing 'cho' must also NOT match 'Chợ'
        guidance_single = rag_service._get_building_type_pccc_guidance({}, "Yêu cầu hệ thống chữa cháy cho nhà kho 1 tầng")
        joined_single = "\n".join(guidance_single)
        self.assertNotIn("Chợ, Trung tâm thương mại", joined_single, f"Matched Market/Mall:\n{joined_single}")
        self.assertIn("Nhà kho", joined_single, f"Should match warehouse guidance:\n{joined_single}")

        # Actual market queries must still match Market/Mall
        for market_q in ("Chợ truyền thống 2 tầng cần yêu cầu gì?", "Quán chợ dân sinh 500 m²"):
            g_market = "\n".join(rag_service._get_building_type_pccc_guidance({}, market_q))
            self.assertIn("Chợ, Trung tâm thương mại", g_market, f"Actual market query '{market_q}' missed Market/Mall:\n{g_market}")


if __name__ == "__main__":
    unittest.main()
