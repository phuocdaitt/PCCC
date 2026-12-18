"""Deterministic scale screening and explicit unknown technical criteria.
Current verified source: replacement Annex III, ND347/2026.
Each building is evaluated independently; output is not compliance certification.
"""
from typing import Any, Dict, List, Optional, Tuple

from app.appraisal_basis import (
    STATUS_INSUFFICIENT,
    STATUS_NOT_REQUIRED,
    STATUS_REQUIRED,
    build_appraisal_basis,
    building_height,
    category_warning,
    effective_height,
    fmt_number,
    pccc_height_value,
    to_number,
)
from app.checklist_data import STANDARDS_CHECKLIST_TEMPLATE

AREA_MISMATCH_WARNING = (
    "Tổng diện tích sàn khai báo không trùng khớp với tích số giữa (diện tích sàn x số tầng), "
    "cần đối chiếu kiểm tra thực tế."
)
REQUIRED_SIGNATURE_WARNING = (
    "Hồ sơ thuộc diện bắt buộc thẩm duyệt: bản thiết kế PCCC cần có chữ ký của tư vấn thiết kế được cấp "
    "chứng chỉ hành nghề."
)
# Các cảnh báo do rules_engine tự sinh (dùng để làm mới/loại trùng khi đọc lại hồ sơ cũ).
DETERMINISTIC_WARNING_PREFIXES = (
    "Thiết kế quy mô lớn bậc chịu lửa",
    "Tổng diện tích sàn khai báo không trùng khớp",
    "Nhóm nhà kho:",
    "Hệ thống CHƯA nhận diện được nhóm công năng",
    "Hệ thống CHƯA có ngưỡng thẩm duyệt riêng",
    "Hồ sơ thuộc diện bắt buộc thẩm duyệt",
)

_KNOWN_RATINGS = ("Bậc I", "Bậc II", "Bậc III", "Bậc IV", "Bậc V")


def _need_data(fields: List[str]) -> tuple:
    return "Cần xem xét", f"Chưa đủ thông số ({', '.join(fields)}) để rà soát mục này — vui lòng bổ sung rồi kiểm duyệt lại."


def _compute_fire_rating_rule(
    pccc_h: float,
    floors: int,
    basements: int,
    volume: Optional[float],
    category: str,
) -> Tuple[Tuple[str, ...], str]:
    """Xác định bậc chịu lửa tối thiểu theo Phụ lục H QCVN 06:2022/BXD chỉ dựa trên tiêu chí thực sự kích hoạt."""
    tier1_triggers: List[str] = []
    if pccc_h > 50:
        tier1_triggers.append(f"chiều cao PCCC {fmt_number(pccc_h)}m > 50m")
    if floors > 16:
        tier1_triggers.append(f"{floors} tầng > 16 tầng")
    if basements >= 2:
        tier1_triggers.append(f"{basements} tầng hầm ≥ 2 tầng hầm")
    if tier1_triggers:
        return (
            ("Bậc I",),
            f"Tối thiểu đạt Bậc I (do {', '.join(tier1_triggers)} theo Phụ lục H QCVN 06:2022/BXD)",
        )

    tier2_triggers: List[str] = []
    if pccc_h > 15:
        tier2_triggers.append(f"chiều cao PCCC {fmt_number(pccc_h)}m > 15m")
    if floors >= 5:
        tier2_triggers.append(f"{floors} tầng ≥ 5 tầng")
    if volume is not None and volume >= 5000:
        tier2_triggers.append(f"khối tích {fmt_number(volume)} m³ ≥ 5.000 m³")
    if basements >= 1:
        tier2_triggers.append(f"có {basements} tầng hầm")
    if category == "karaoke_entertainment":
        tier2_triggers.append("cơ sở kinh doanh karaoke/vũ trường")
    if tier2_triggers:
        return (
            ("Bậc I", "Bậc II"),
            f"Tối thiểu đạt Bậc II (do {', '.join(tier2_triggers)} theo Phụ lục H QCVN 06:2022/BXD)",
        )

    tier3_triggers: List[str] = []
    if pccc_h > 9:
        tier3_triggers.append(f"chiều cao PCCC {fmt_number(pccc_h)}m > 9m")
    if floors >= 3:
        tier3_triggers.append(f"{floors} tầng (3–4 tầng)")
    if volume is not None and volume >= 1500:
        tier3_triggers.append(f"khối tích {fmt_number(volume)} m³ ≥ 1.500 m³")
    if tier3_triggers:
        return (
            ("Bậc I", "Bậc II", "Bậc III"),
            f"Cho phép từ Bậc III trở lên (do {', '.join(tier3_triggers)} theo Phụ lục H QCVN 06:2022/BXD)",
        )

    return (
        ("Bậc I", "Bậc II", "Bậc III", "Bậc IV"),
        "Cho phép đến Bậc IV (nhà thấp tầng ≤ 2 tầng, chiều cao PCCC ≤ 9m theo QCVN 06:2022/BXD)",
    )


def _evaluate_auto_alarm_reasons(
    *,
    category: str,
    floors: int,
    pccc_h: float,
    est_area: float,
    volume: Optional[float],
    hazard_class: str,
    rack_h: float,
) -> List[str]:
    reasons: List[str] = []
    if category == "karaoke_entertainment":
        reasons.append("cơ sở kinh doanh karaoke/vũ trường")
    elif category == "warehouse":
        if rack_h > 5.5:
            reasons.append(f"nhà kho xếp giá đỡ kệ cao ({fmt_number(rack_h)}m > 5,5m)")
        if hazard_class in ("A", "B", "C"):
            if est_area >= 500:
                reasons.append(f"nhà kho hạng {hazard_class} có diện tích sàn {fmt_number(est_area)} m² (≥ 500 m²)")
            if volume is not None and volume >= 2500:
                reasons.append(f"nhà kho hạng {hazard_class} có khối tích {fmt_number(volume)} m³ (≥ 2.500 m³)")
        elif hazard_class in ("D", "E"):
            if est_area >= 3000:
                reasons.append(f"nhà kho hạng {hazard_class} có diện tích sàn {fmt_number(est_area)} m² (≥ 3.000 m²)")
        else:
            if est_area >= 1000:
                reasons.append(f"nhà kho có diện tích sàn {fmt_number(est_area)} m² (≥ 1.000 m²)")
            if volume is not None and volume >= 3000:
                reasons.append(f"nhà kho có khối tích {fmt_number(volume)} m³ (≥ 3.000 m³)")
    elif category == "factory":
        if hazard_class in ("A", "B", "C"):
            if est_area >= 500:
                reasons.append(f"nhà xưởng hạng {hazard_class} có diện tích sàn {fmt_number(est_area)} m² (≥ 500 m²)")
            if volume is not None and volume >= 2500:
                reasons.append(f"nhà xưởng hạng {hazard_class} có khối tích {fmt_number(volume)} m³ (≥ 2.500 m³)")
        elif not hazard_class:
            if est_area >= 1000:
                reasons.append(f"nhà xưởng có diện tích sàn {fmt_number(est_area)} m² (≥ 1.000 m²)")
            if volume is not None and volume >= 3000:
                reasons.append(f"nhà xưởng có khối tích {fmt_number(volume)} m³ (≥ 3.000 m³)")
    else:
        if floors >= 7:
            reasons.append(f"quy mô {floors} tầng (≥ 7 tầng)")
        if pccc_h >= 25:
            reasons.append(f"chiều cao PCCC {fmt_number(pccc_h)}m (≥ 25m)")
        if est_area >= 3000:
            reasons.append(f"tổng diện tích sàn {fmt_number(est_area)} m² (≥ 3.000 m²)")
        if volume is not None and volume >= 5000:
            reasons.append(f"khối tích {fmt_number(volume)} m³ (≥ 5.000 m³)")
        if category in ("market_mall", "office_hotel", "garage", "hospital_medical", "fuel_energy", "school", "assembly"):
            if category == "fuel_energy":
                reasons.append("cơ sở kinh doanh xăng dầu / khí đốt")
            if est_area >= 1000 and est_area < 3000:
                reasons.append(f"diện tích sàn {fmt_number(est_area)} m² (≥ 1.000 m²)")
            if volume is not None and 3000 <= volume < 5000:
                reasons.append(f"khối tích {fmt_number(volume)} m³ (≥ 3.000 m³)")
    return reasons


def _evaluate_indoor_hydrant_reasons(
    *,
    category: str,
    floors: int,
    pccc_h: float,
    est_area: float,
    volume: Optional[float],
    hazard_class: str,
    commercial_ratio: Optional[float],
) -> List[str]:
    """Đánh giá họng nước chữa cháy trong nhà theo QCVN 10:2025/BCA Phụ lục B, Bảng B.1.
    Chỉ trả về các tiêu chí thực sự đạt ngưỡng (không bao giờ in cứng > 12m hay >= 5.000 m³)."""
    reasons: List[str] = []
    if category == "mixed_residential":
        if commercial_ratio is None or commercial_ratio <= 70:
            if floors >= 7:
                reasons.append(f"nhà ở kết hợp kinh doanh cao {floors} tầng (≥ 7 tầng)")
            if pccc_h >= 25:
                reasons.append(f"chiều cao PCCC {fmt_number(pccc_h)}m (≥ 25m)")
            if volume is not None and volume >= 5000:
                reasons.append(f"khối tích {fmt_number(volume)} m³ (≥ 5.000 m³)")
        else:
            if floors >= 5:
                reasons.append(f"phần kinh doanh > 70% với {floors} tầng (≥ 5 tầng)")
            if pccc_h > 12:
                reasons.append(f"phần kinh doanh > 70% với chiều cao PCCC {fmt_number(pccc_h)}m (> 12m)")
            if volume is not None and volume >= 5000:
                reasons.append(f"khối tích {fmt_number(volume)} m³ (≥ 5.000 m³)")
    elif category == "private_house":
        if floors >= 7:
            reasons.append(f"nhà ở riêng lẻ cao {floors} tầng (≥ 7 tầng)")
        if pccc_h >= 25:
            reasons.append(f"chiều cao PCCC {fmt_number(pccc_h)}m (≥ 25m)")
        if volume is not None and volume >= 5000:
            reasons.append(f"khối tích {fmt_number(volume)} m³ (≥ 5.000 m³)")
    elif category in ("warehouse", "factory"):
        kind = "nhà kho" if category == "warehouse" else "nhà xưởng"
        if hazard_class in ("A", "B", "C", "D"):
            if est_area >= 500:
                reasons.append(f"{kind} hạng {hazard_class} có tổng diện tích sàn {fmt_number(est_area)} m² (≥ 500 m²)")
            if volume is not None and volume >= 5000:
                reasons.append(f"{kind} hạng {hazard_class} có khối tích {fmt_number(volume)} m³ (≥ 5.000 m³)")
        elif hazard_class == "E":
            if volume is not None and volume >= 10000:
                reasons.append(f"{kind} hạng E có khối tích {fmt_number(volume)} m³ (≥ 10.000 m³)")
        else:
            if est_area >= 1000:
                reasons.append(f"{kind} có diện tích sàn {fmt_number(est_area)} m² (≥ 1.000 m²)")
            if volume is not None and volume >= 5000:
                reasons.append(f"{kind} có khối tích {fmt_number(volume)} m³ (≥ 5.000 m³)")
    elif category == "karaoke_entertainment":
        reasons.append("cơ sở kinh doanh karaoke/vũ trường")
        if floors >= 5:
            reasons.append(f"quy mô {floors} tầng (≥ 5 tầng)")
        if pccc_h > 12:
            reasons.append(f"chiều cao PCCC {fmt_number(pccc_h)}m (> 12m)")
        if volume is not None and volume >= 5000:
            reasons.append(f"khối tích {fmt_number(volume)} m³ (≥ 5.000 m³)")
    else:
        if volume is not None and volume >= 5000:
            reasons.append(f"khối tích {fmt_number(volume)} m³ (≥ 5.000 m³)")
        if pccc_h > 12:
            reasons.append(f"chiều cao PCCC {fmt_number(pccc_h)}m (> 12m)")
        if floors >= 5:
            reasons.append(f"quy mô {floors} tầng (≥ 5 tầng)")
        if category in ("market_mall", "garage", "hospital_medical", "fuel_energy", "assembly") and est_area >= 1000:
            reasons.append(f"diện tích sàn {fmt_number(est_area)} m² (≥ 1.000 m²)")
    return reasons


def _evaluate_sprinkler_reasons(
    *,
    category: str,
    ptype: str,
    floors: int,
    basements: int,
    pccc_h: float,
    est_area: float,
    hazard_class: str,
    goods_type: str,
    rack_h: float,
    raw_rack_h: Optional[float],
    commercial_ratio: Optional[float],
) -> List[str]:
    """Đánh giá hệ thống Sprinkler tự động theo QCVN 10:2025/BCA Phụ lục A, Bảng A.1."""
    reasons: List[str] = []
    if category == "warehouse":
        is_high_rack = rack_h > 5.5 or (
            raw_rack_h is None and any(k in ptype for k in ("kệ cao", "giá đỡ"))
        )
        if is_high_rack:
            detail = f"chiều cao xếp kệ {fmt_number(rack_h)}m > 5,5m" if rack_h > 5.5 else "kho xếp giá đỡ kệ cao > 5,5m"
            reasons.append(f"{detail} (TCVN 14496:2025 & Bảng A.1 QCVN 10:2025/BCA)")
        elif goods_type == "non_combustible" or hazard_class == "E":
            pass
        elif goods_type == "grain_agri":
            if est_area >= 3000:
                reasons.append(f"kho nông sản dạng hạt diện tích {fmt_number(est_area)} m² (≥ 3.000 m²)")
        else:
            if hazard_class in ("A", "B") and est_area >= 500:
                reasons.append(f"nhà kho hạng {hazard_class} diện tích {fmt_number(est_area)} m² (≥ 500 m²)")
            elif hazard_class == "C" and est_area >= 1000:
                reasons.append(f"nhà kho hạng C chứa hàng dễ cháy diện tích {fmt_number(est_area)} m² (≥ 1.000 m²)")
            elif basements >= 1 and est_area >= 500:
                reasons.append(f"kho có tầng hầm diện tích {fmt_number(est_area)} m² (≥ 500 m²)")
    elif category == "factory":
        if hazard_class in ("A", "B") and est_area >= 500:
            reasons.append(f"nhà xưởng hạng {hazard_class} diện tích {fmt_number(est_area)} m² (≥ 500 m²)")
        elif hazard_class == "C" and est_area >= 1000:
            reasons.append(f"nhà xưởng hạng C diện tích {fmt_number(est_area)} m² (≥ 1.000 m²)")
        elif not hazard_class and est_area >= 2000:
            reasons.append(f"nhà xưởng diện tích {fmt_number(est_area)} m² (≥ 2.000 m²)")
        if basements >= 1 and est_area >= 1000:
            reasons.append(f"có {basements} tầng hầm với diện tích {fmt_number(est_area)} m² (≥ 1.000 m²)")
    elif category in ("mixed_residential", "private_house"):
        if pccc_h >= 30:
            reasons.append(f"chiều cao PCCC {fmt_number(pccc_h)}m (≥ 30m)")
        if basements >= 1 and est_area >= 1000:
            reasons.append(f"có {basements} tầng hầm với diện tích {fmt_number(est_area)} m² (≥ 1.000 m²)")
        if commercial_ratio is not None and commercial_ratio > 70 and est_area >= 1000:
            reasons.append(f"phần kinh doanh > 70% với diện tích sàn {fmt_number(est_area)} m² (≥ 1.000 m²)")
    elif category == "karaoke_entertainment":
        reasons.append("cơ sở kinh doanh karaoke/vũ trường")
    else:
        if pccc_h >= 25:
            reasons.append(f"chiều cao PCCC {fmt_number(pccc_h)}m (≥ 25m)")
        if basements >= 1 and est_area >= 1000:
            reasons.append(f"có {basements} tầng hầm với diện tích {fmt_number(est_area)} m² (≥ 1.000 m²)")
        if category in ("market_mall", "garage", "assembly") and est_area >= 2000:
            reasons.append(f"tổng diện tích sàn {fmt_number(est_area)} m² (≥ 2.000 m²)")
    return reasons


def _evaluate_technical_item(
    stt: int,
    template: Dict[str, Any],
    *,
    floors: int,
    basements: int,
    floor_area: float,
    est_area: float,
    pccc_h: float,
    build_h: float,
    volume: Optional[float],
    fire_rating: str,
    category: str,
    ptype: str,
    hazard_class: str,
    goods_type: str,
    rack_h: float,
    raw_rack_h: Optional[float],
    commercial_ratio: Optional[float],
    status: str,
    obligations: Dict[str, Dict[str, Any]],
    allowed_ratings: Tuple[str, ...],
    min_rating_text: str,
) -> Dict[str, Any]:
    """Chấm điểm tự động 16 hạng mục kỹ thuật & pháp lý (stt 2..17) theo QCVN 06:2022/BXD, QCVN 10:2025/BCA & NĐ 105/2025/NĐ-CP."""
    alarm_reasons = _evaluate_auto_alarm_reasons(
        category=category,
        floors=floors,
        pccc_h=pccc_h,
        est_area=est_area,
        volume=volume,
        hazard_class=hazard_class,
        rack_h=rack_h,
    )
    req_auto_alarm = bool(alarm_reasons)

    hydrant_reasons = _evaluate_indoor_hydrant_reasons(
        category=category,
        floors=floors,
        pccc_h=pccc_h,
        est_area=est_area,
        volume=volume,
        hazard_class=hazard_class,
        commercial_ratio=commercial_ratio,
    )
    req_indoor_hydrant = bool(hydrant_reasons)

    sprinkler_reasons = _evaluate_sprinkler_reasons(
        category=category,
        ptype=ptype,
        floors=floors,
        basements=basements,
        pccc_h=pccc_h,
        est_area=est_area,
        hazard_class=hazard_class,
        goods_type=goods_type,
        rack_h=rack_h,
        raw_rack_h=raw_rack_h,
        commercial_ratio=commercial_ratio,
    )
    req_sprinkler = bool(sprinkler_reasons)

    floors_label = f"{floors} tầng" if floors > 0 else "chưa khai báo số tầng"
    vol_text = f"khối tích {fmt_number(volume)} m³" if volume is not None else "chưa nhập khối tích"
    if floors == 1 and basements == 0:
        height_desc = (
            f"cao đỉnh mái {fmt_number(build_h)}m (chiều cao PCCC 0m)"
            if build_h > 0
            else "chiều cao PCCC 0m (nhà 1 tầng)"
        )
    elif pccc_h > 0:
        height_desc = f"cao PCCC {fmt_number(pccc_h)}m"
    else:
        height_desc = "chưa nhập chiều cao PCCC"

    result = "Cần xem xét"
    note = ""
    reference = template["reference"]

    if stt == 2:
        if fire_rating in _KNOWN_RATINGS:
            if fire_rating in allowed_ratings:
                result = "Đạt"
                note = (
                    f"Bậc chịu lửa khai báo ({fire_rating}) đáp ứng yêu cầu ({min_rating_text}) cho quy mô "
                    f"{floors_label}, {height_desc}, {vol_text}."
                )
            else:
                result = "Không đạt"
                note = (
                    f"Không đạt bậc chịu lửa: Quy mô {floors_label}, {height_desc}, {vol_text} "
                    f"yêu cầu {min_rating_text}, nhưng đang khai báo {fire_rating}."
                )
        else:
            result = "Cần bổ sung hồ sơ"
            note = (
                f"Chưa khai báo bậc chịu lửa cho công trình ({floors_label}, {height_desc}, {vol_text}) — "
                f"yêu cầu thiết kế {min_rating_text}. Vui lòng bổ sung bậc chịu lửa trên bản vẽ thuyết minh để đối chiếu."
            )

    elif stt == 3:
        result = "Cần đo đạc"
        if pccc_h > 28 or (volume is not None and volume >= 10000) or fire_rating in ("Bậc IV", "Bậc V"):
            note = (
                f"Công trình ({height_desc}, {vol_text}, {fire_rating or 'chưa chọn bậc chịu lửa'}): "
                "bắt buộc đo đạc khoảng cách phòng cháy chống cháy ≥ 8m–10m và kiểm tra đường/bãi đỗ xe chữa cháy theo Phụ lục E QCVN 06:2022/BXD."
            )
        else:
            note = (
                f"Đo đạc thực tế khoảng cách PCCC đến công trình lân cận (≥ 6m với Bậc I/II, ≥ 8m với Bậc III) hoặc kiểm tra "
                f"tường ngăn cháy đặc REI 45 phía tiếp giáp ({height_desc}, {vol_text})."
            )

    elif stt == 4:
        if category == "private_house" and floors <= 3 and (volume is None or volume < 1500):
            result = "Không bắt buộc"
            note = "Nhà ở riêng lẻ thuần túy không bố trí khu kinh doanh thương mại nên không bắt buộc tường ngăn cháy phân chia công năng."
        elif category == "mixed_residential":
            result = "Khuyến nghị mạnh"
            note = (
                f"Công trình {floors_label} ({height_desc}, {vol_text}) cần ngăn cách khu vực "
                "kinh doanh với khu vực ở và buồng thang thoát nạn bằng tường ngăn cháy EI 45, sàn REI 45 và cửa chống cháy EI 30 tự đóng."
            )
        elif category in ("warehouse", "factory"):
            kind = "nhà kho" if category == "warehouse" else "nhà xưởng"
            result = "Cần xem xét"
            note = (
                f"Công trình {kind} độc lập ({floors_label}, {height_desc}, {vol_text}): kiểm tra diện tích khoang cháy tối đa "
                "theo bậc chịu lửa và hạng nguy hiểm cháy nổ; bố trí tường/vách ngăn cháy phân chia khoang cháy hoặc ngăn cách với "
                "gian kỹ thuật, văn phòng phụ trợ (nếu có) theo Mục 4 QCVN 06:2022/BXD."
            )
        else:
            result = "Khuyến nghị"
            note = (
                f"Công trình {floors_label} ({height_desc}, {vol_text}): rà soát phân chia khoang cháy và ngăn cháy lan giữa "
                "các gian phòng có nguy cơ cháy cao (kho phụ trợ, phòng kỹ thuật điện/máy phát) với lối thoát nạn theo QCVN 06:2022/BXD."
            )

    elif stt == 5:
        if floors <= 1 and basements == 0:
            result = "Không bắt buộc"
            note = (
                "Công trình quy mô 1 tầng nổi, không có tầng hầm nên không phát sinh cầu thang bộ thoát nạn giữa các tầng "
                "(chỉ cần đảm bảo lối ra thoát nạn trực tiếp ra ngoài tại tầng 1)."
            )
        elif pccc_h > 28 or floors >= 10:
            result = "Bắt buộc trang bị"
            triggers_5 = []
            if pccc_h > 28:
                triggers_5.append(f"chiều cao PCCC {fmt_number(pccc_h)}m (> 28m)")
            if floors >= 10:
                triggers_5.append(f"{floors} tầng (≥ 10 tầng)")
            note = (
                f"Do {', '.join(triggers_5)}, bắt buộc thiết kế buồng thang bộ không nhiễm khói loại N1 (hoặc N2/N3 có tăng áp), "
                "tối thiểu 02 thang thoát nạn, bản thang rộng ≥ 1,20m theo QCVN 06:2022/BXD (cần đối chiếu bản vẽ thiết kế)."
            )
        elif pccc_h > 9 or floors >= 4 or category == "karaoke_entertainment":
            result = "Cần đo đạc"
            triggers_5b = []
            if pccc_h > 9:
                triggers_5b.append(f"chiều cao PCCC {fmt_number(pccc_h)}m (> 9m)")
            if floors >= 4:
                triggers_5b.append(f"{floors} tầng (≥ 4 tầng)")
            if category == "karaoke_entertainment":
                triggers_5b.append("cơ sở karaoke/vũ trường")
            note = (
                f"Do {', '.join(triggers_5b)}, cần bố trí và đo đạc buồng thang bộ kín loại L1/L2 "
                "(không dùng thang bộ hở thông tầng), bề rộng thông thủy bản thang ≥ 1,05m (công cộng/karaoke ≥ 1,20m)."
            )
        else:
            result = "Đạt"
            note = (
                f"Công trình {floors_label} ({height_desc}) được phép bố trí cầu thang bộ thoát nạn trong nhà "
                "(loại 2) với bề rộng thông thủy bản thang ≥ 0,90m–1,05m theo QCVN 06:2022/BXD."
            )

    elif stt == 6:
        if (
            floors >= 7
            or pccc_h > 21
            or floor_area > 300
            or (volume is not None and volume >= 5000)
            or category == "karaoke_entertainment"
        ):
            result = "Khuyến nghị mạnh"
            note = (
                f"Quy mô {floors_label}, {height_desc}, {vol_text} yêu cầu tối thiểu "
                "02 lối ra thoát nạn độc lập mỗi tầng; cửa thoát nạn tầng 1 mở ra ngoài rộng thông thủy ≥ 0,90m–1,20m."
            )
        else:
            result = "Đạt"
            note = (
                f"Quy mô {floors_label}, {height_desc}, {vol_text} đáp ứng điều kiện bố trí "
                "lối thoát nạn trực tiếp ra ngoài tại tầng 1 với cửa mở xuôi chiều thoát nạn rộng ≥ 0,90m."
            )

    elif stt == 7:
        if category == "private_house" and floors <= 3 and pccc_h <= 9:
            result = "Khuyến nghị"
            note = "Nhà ở riêng lẻ thấp tầng (≤ 3 tầng, cao PCCC ≤ 9m) khuyến khích lắp đèn chiếu sáng sự cố tự nạp điện tại cầu thang."
        else:
            result = "Khuyến nghị mạnh"
            note = (
                f"Cần lắp đặt đèn chiếu sáng sự cố (≥ 1 lux) và đèn chỉ dẫn thoát nạn EXIT (pin dự phòng ≥ 2 giờ) "
                f"dọc lối đi, cửa thoát nạn cho công trình {floors_label} ({height_desc})."
            )

    elif stt == 8:
        min_bins = max(max(floors, 1) * 2, int(round(est_area / 75)) if est_area > 0 else 2)
        if (
            (volume is not None and volume >= 5000)
            or floors >= 7
            or category in ("karaoke_entertainment", "warehouse", "factory", "fuel_energy", "hospital_medical")
        ):
            result = "Khuyến nghị mạnh"
            note = (
                f"Quy mô {floors_label}, {fmt_number(est_area)} m² sàn ({vol_text}) yêu cầu trang bị tối thiểu "
                f"{min_bins} bình chữa cháy xách tay (bột ABC ≥ 4kg và khí CO2 ≥ 3kg), khoảng cách di chuyển ≤ 20m."
            )
        else:
            result = "Đạt"
            note = (
                f"Định mức trang bị tối thiểu {min_bins} bình chữa cháy xách tay (bột ABC ≥ 4kg hoặc CO2 ≥ 3kg, tối thiểu "
                f"2 bình/tầng, bán kính bảo vệ ≤ 25m) phù hợp quy mô {floors_label} ({fmt_number(est_area)} m² sàn)."
            )

    elif stt == 9:
        if req_auto_alarm:
            result = "Bắt buộc trang bị"
            note = (
                f"Bắt buộc trang bị hệ thống báo cháy tự động trung tâm theo Phụ lục A QCVN 10:2025/BCA do: "
                f"{'; '.join(alarm_reasons)} (cần kiểm tra/bổ sung bản vẽ thiết kế hệ thống báo cháy)."
            )
        else:
            result = "Không bắt buộc"
            note = (
                f"Quy mô {floors_label}, {height_desc}, sàn {fmt_number(est_area)} m², {vol_text} "
                "chưa thuộc diện bắt buộc trang bị hệ thống báo cháy tự động trung tâm theo Phụ lục A QCVN 10:2025/BCA."
            )

    elif stt == 10:
        if req_auto_alarm:
            result = "Không bắt buộc"
            note = "Công trình đã thuộc diện bắt buộc trang bị hệ thống báo cháy tự động trung tâm (mục 9) nên không dùng đầu báo độc lập đơn lẻ thay thế."
        elif floors >= 5 or pccc_h > 15 or (volume is not None and volume >= 3000):
            result = "Khuyến nghị mạnh"
            note = (
                f"Công trình {floors_label} ({height_desc}, {vol_text}) cần lắp đặt "
                "hệ thống cảm biến khói/nhiệt độc lập có liên động âm thanh còi báo động toàn nhà."
            )
        else:
            result = "Khuyến nghị"
            note = (
                f"Quy mô {floors_label} ({height_desc}, {vol_text}) phù hợp phương án "
                "lắp đặt đầu báo khói độc lập liên động tại từng tầng và khu kinh doanh theo Điều 2.1 QCVN 10:2025/BCA."
            )

    elif stt == 11:
        if req_indoor_hydrant:
            result = "Bắt buộc trang bị"
            note = (
                f"Bắt buộc trang bị hệ thống họng nước chữa cháy trong nhà theo QCVN 10:2025/BCA (Phụ lục B, Bảng B.1) do: "
                f"{'; '.join(hydrant_reasons)} (lưu lượng ≥ 2,5 L/s, họng DN50/DN65; cần đối chiếu/bổ sung bản vẽ thiết kế)."
            )
        else:
            result = "Không bắt buộc"
            if category == "mixed_residential" and (commercial_ratio is None or commercial_ratio <= 70):
                note = (
                    f"Nhà ở riêng lẻ kết hợp kinh doanh ({floors_label}, {height_desc}, {vol_text}, phần kinh doanh ≤ 70%) "
                    "chưa đạt ngưỡng ≥ 7 tầng theo Bảng B.1 Phụ lục B QCVN 10:2025/BCA nên không bắt buộc họng nước chữa cháy trong nhà."
                )
            else:
                note = (
                    f"Quy mô {floors_label}, {height_desc}, sàn {fmt_number(est_area)} m², {vol_text} "
                    "nằm dưới ngưỡng bắt buộc trang bị họng nước chữa cháy trong nhà theo Bảng B.1 Phụ lục B QCVN 10:2025/BCA."
                )

    elif stt == 12:
        if req_sprinkler:
            result = "Bắt buộc trang bị"
            note = (
                f"Bắt buộc trang bị hệ thống chữa cháy tự động Sprinkler theo Bảng A.1 QCVN 10:2025/BCA do: "
                f"{'; '.join(sprinkler_reasons)} (cần kiểm tra/bổ sung bản vẽ thiết kế hệ thống Sprinkler)."
            )
        else:
            result = "Không bắt buộc"
            if category == "warehouse" and goods_type == "grain_agri":
                note = (
                    f"Nhà kho hàng nông sản dạng hạt/đóng bao không xếp kệ cao > 5,5m với diện tích {fmt_number(est_area)} m² (< 3.000 m²) "
                    "không thuộc diện bắt buộc lắp đặt hệ thống chữa cháy tự động Sprinkler theo Bảng A.1 QCVN 10:2025/BCA."
                )
            elif category in ("mixed_residential", "private_house"):
                note = (
                    f"Nhà ở / nhà ở kết hợp kinh doanh ({floors_label}, {height_desc} < 30m) "
                    "không thuộc diện bắt buộc lắp đặt hệ thống chữa cháy tự động Sprinkler theo Bảng A.1 QCVN 10:2025/BCA."
                )
            else:
                note = (
                    f"Quy mô {floors_label}, {height_desc}, sàn {fmt_number(est_area)} m², {vol_text} "
                    "chưa thuộc diện bắt buộc lắp đặt hệ thống chữa cháy tự động Sprinkler theo Bảng A.1 QCVN 10:2025/BCA."
                )

    elif stt == 13:
        if volume is None:
            result = "Cần bổ sung hồ sơ"
            note = (
                "Chưa nhập khối tích công trình — cần bổ sung khối tích (m³) để tính lưu lượng nước chữa cháy ngoài nhà "
                "và dung tích bể nước chữa cháy dự trữ theo Phần 5 QCVN 06:2022/BXD & QCVN 10:2025/BCA."
            )
        elif volume >= 5000 or pccc_h > 15 or floors >= 7:
            flow_ls = 20 if (volume >= 15000 or pccc_h >= 28) else 15
            tank_m3 = int(flow_ls * 3.6 * 2)
            result = "Cần xem xét"
            note = (
                f"Khối tích {fmt_number(volume)} m³ ({height_desc}) yêu cầu lưu lượng nước chữa cháy ngoài nhà "
                f"≥ {flow_ls} L/s; phải có trụ nước đô thị trong bán kính ≤ 150m hoặc bể nước chữa cháy dự trữ ≥ {tank_m3} m³."
            )
        else:
            result = "Khuyến nghị"
            note = (
                f"Khối tích {fmt_number(volume)} m³ (< 5.000 m³) yêu cầu lưu lượng cấp nước chữa cháy ngoài nhà 10 L/s; "
                "đảm bảo khoảng cách đến trụ nước chữa cháy đô thị ≤ 150m hoặc trang bị bể dự trữ ≥ 18 m³."
            )

    elif stt == 14:
        pl1 = obligations.get("fireManagement") or {}
        pl1_status = pl1.get("status")
        reference = pl1.get("legalRef") or "Nghị định 105/2025/NĐ-CP, Phụ lục I"
        if pl1_status == STATUS_REQUIRED:
            result = "Bắt buộc thực hiện"
            note = pl1.get("summary") or "Thuộc diện quản lý về PCCC theo Phụ lục I Nghị định 105/2025/NĐ-CP."
        elif pl1_status == STATUS_NOT_REQUIRED:
            result = "Không bắt buộc"
            note = pl1.get("summary") or "Không thuộc danh mục cơ sở phải khai báo CSDL PCCC theo Phụ lục I NĐ 105/2025/NĐ-CP."
        else:
            result = "Cần xem xét"
            note = pl1.get("summary") or "Cần bổ sung thông số để xác định thuộc Phụ lục I NĐ 105/2025/NĐ-CP."

    elif stt == 15:
        pl1_status = (obligations.get("fireManagement") or {}).get("status")
        pl2 = obligations.get("fireHazardFacility") or {}
        pl2_status = pl2.get("status")
        reference = "Nghị định 105/2025/NĐ-CP, Phụ lục I & Phụ lục II"
        if pl2_status == STATUS_REQUIRED or status == STATUS_REQUIRED or req_auto_alarm:
            result = "Bắt buộc thực hiện"
            note = (
                f"{pl2.get('summary') or ''} Công trình bắt buộc lắp đặt thiết bị truyền tin báo cháy sự cố kết nối "
                "Hệ thống CSDL về PCCC theo Nghị định 105/2025/NĐ-CP."
            ).strip()
        elif pl1_status == STATUS_REQUIRED:
            result = "Bắt buộc thực hiện"
            note = (
                "Cơ sở thuộc diện quản lý về PCCC (Phụ lục I NĐ 105/2025/NĐ-CP) cần thực hiện lộ trình trang bị "
                "thiết bị truyền tin báo cháy sự cố kết nối CSDL PCCC."
            )
        elif pl1_status == STATUS_NOT_REQUIRED and pl2_status == STATUS_NOT_REQUIRED:
            result = "Không bắt buộc"
            note = "Công trình không thuộc diện quản lý PCCC (Phụ lục I/II NĐ 105/2025/NĐ-CP) và không bắt buộc báo cháy tự động."
        else:
            result = "Cần xem xét"
            note = "Cần bổ sung thông số quy mô/hạng cháy để xác định nghĩa vụ lắp đặt thiết bị truyền tin báo cháy sự cố theo NĐ 105/2025/NĐ-CP."

    elif stt == 16:
        pl7 = obligations.get("compulsoryInsurance") or {}
        pl7_status = pl7.get("status")
        reference = pl7.get("legalRef") or "Nghị định 105/2025/NĐ-CP, Phụ lục VII"
        if pl7_status == STATUS_REQUIRED:
            result = "Bắt buộc thực hiện"
            note = pl7.get("summary") or "Thuộc Danh mục cơ sở phải mua bảo hiểm cháy, nổ bắt buộc theo Phụ lục VII NĐ 105/2025/NĐ-CP."
        elif pl7_status == STATUS_NOT_REQUIRED:
            result = "Không bắt buộc"
            note = pl7.get("summary") or "Không thuộc Danh mục mua bảo hiểm cháy, nổ bắt buộc theo Phụ lục VII NĐ 105/2025/NĐ-CP."
        else:
            result = "Cần xem xét"
            note = pl7.get("summary") or "Cần bổ sung thông số để đối chiếu Phụ lục VII Nghị định 105/2025/NĐ-CP."

    elif stt == 17:
        result = "Lưu ý vận hành"
        note = (
            "Chủ cơ sở / chủ đầu tư có trách nhiệm tổ chức tự kiểm tra an toàn PCCC định kỳ tối thiểu 1 tháng/lần đối với "
            "hệ thống điện, lối thoát nạn, đèn EXIT và bình chữa cháy theo Nghị định 105/2025/NĐ-CP "
            "(hạng mục quản lý vận hành — chưa có bằng chứng kiểm tra thực tế nên không tự động chấm Đạt)."
        )

    return {
        "stt": stt,
        "category": template.get("category") or template["criteria"],
        "criteria": template["criteria"],
        "result": result,
        "requirement": template["requirement"],
        "note": note,
        "reference": reference,
    }


def evaluate_appraisal(project: Dict[str, Any]) -> Dict[str, Any]:
    if project.get("components"):
        return evaluate_components(project)
    basis = build_appraisal_basis(project)
    status = basis["status"]
    category = basis["category"]

    floor_area, floors_val, total, raw_volume, basements_val = (
        to_number(project.get(k)) for k in ("floorArea", "floors", "totalFloorArea", "volume", "basements")
    )
    floors = int(floors_val)
    basements = int(basements_val)
    h = effective_height(project)
    build_h = building_height(project)
    pccc_h = pccc_height_value(project)
    est_area = total if total > 0 else (floor_area * floors if floor_area > 0 and floors > 0 else 0.0)
    volume: Optional[float] = raw_volume if raw_volume > 0 else None
    fire_rating = str(project.get("fireRating") or "").strip()
    ptype = str(project.get("type") or "").strip().lower()
    hazard_class = str(project.get("hazardClass") or "").strip().upper()
    goods_type = str(project.get("warehouseGoodsType") or "").strip()
    raw_rack_val = project.get("storageRackHeight")
    raw_rack_h: Optional[float] = to_number(raw_rack_val) if raw_rack_val is not None and raw_rack_val != "" else None
    rack_h = raw_rack_h if raw_rack_h is not None else 0.0
    raw_ratio_val = project.get("commercialAreaRatio")
    commercial_ratio: Optional[float] = (
        to_number(raw_ratio_val) if raw_ratio_val is not None and raw_ratio_val != "" else None
    )
    obligations: Dict[str, Dict[str, Any]] = basis.get("statutoryObligations") or {}

    has_tech_inputs = (
        h > 0
        or raw_volume > 0
        or status in (STATUS_REQUIRED, STATUS_NOT_REQUIRED)
    )

    allowed_ratings, min_rating_text = _compute_fire_rating_rule(pccc_h, floors, basements, volume, category)
    if has_tech_inputs:
        basis["minFireRatingText"] = min_rating_text

    checklist = []
    for t in STANDARDS_CHECKLIST_TEMPLATE:
        if t["stt"] == 1:
            checklist.append({
                "stt": 1,
                "category": t.get("category") or t["criteria"],
                "criteria": t["criteria"],
                "result": (
                    "Thuộc diện thẩm định"
                    if status == STATUS_REQUIRED
                    else "Dưới ngưỡng danh mục"
                    if status == STATUS_NOT_REQUIRED
                    else "Cần xem xét"
                ),
                "requirement": "Xác nhận phân loại, quy mô, thẩm quyền.",
                "note": basis["summary"],
                "reference": (
                    "Nghị định 347/2026/NĐ-CP, Phụ lục III thay thế; Điều 6, Điều 9 Nghị định 105/2025 đã sửa đổi"
                    if basis["thresholdSource"] == "statutory"
                    else "Chưa tìm thấy quy định phù hợp trong bộ quy tắc đã xác minh"
                ),
            })
        elif has_tech_inputs:
            checklist.append(
                _evaluate_technical_item(
                    t["stt"],
                    t,
                    floors=floors,
                    basements=basements,
                    floor_area=floor_area,
                    est_area=est_area,
                    pccc_h=pccc_h,
                    build_h=build_h,
                    volume=volume,
                    fire_rating=fire_rating,
                    category=category,
                    ptype=ptype,
                    hazard_class=hazard_class,
                    goods_type=goods_type,
                    rack_h=rack_h,
                    raw_rack_h=raw_rack_h,
                    commercial_ratio=commercial_ratio,
                    status=status,
                    obligations=obligations,
                    allowed_ratings=allowed_ratings,
                    min_rating_text=min_rating_text,
                )
            )
        else:
            checklist.append({
                "stt": t["stt"],
                "category": t.get("category") or t["criteria"],
                "criteria": t["criteria"],
                "result": "Cần xem xét",
                "requirement": "Xác định điều kiện áp dụng và kiểm tra hồ sơ, bản vẽ hoặc bằng chứng thực tế.",
                "note": (
                    f"Không tìm thấy quy định phù hợp cho {t['criteria'].lower()} trong bộ quy tắc đã xác minh của chương trình. "
                    "Không đủ căn cứ chấm đạt/không đạt; cần kỹ sư bổ sung quy định áp dụng và bằng chứng thực tế."
                ),
                "reference": "Chưa tìm thấy quy định phù hợp trong bộ quy tắc đã xác minh",
            })

    warnings = ["Kết quả là sàng lọc sơ bộ; không phải chứng nhận tuân thủ, văn bản thẩm định hoặc nghiệm thu PCCC."]
    if not has_tech_inputs:
        warnings.append(
            "Không tìm thấy quy định phù hợp đã được mã hóa và xác minh cho các hạng mục kỹ thuật còn lại. "
            "Không suy diễn kết luận từ ngưỡng quy mô; không có nghĩa pháp luật không quy định các hạng mục này."
        )
    else:
        failed_items = [c["criteria"] for c in checklist[1:] if c["result"] == "Không đạt"]
        if failed_items:
            warnings.append(
                f"Phát hiện {len(failed_items)} hạng mục kỹ thuật không đạt theo thông số đã khai báo: "
                + ", ".join(failed_items)
                + "."
            )
        mandatory_equip = [c["criteria"] for c in checklist[1:] if c["result"] == "Bắt buộc trang bị"]
        if mandatory_equip:
            warnings.append(
                f"Các hệ thống kỹ thuật bắt buộc trang bị cần đối chiếu/bổ sung bản vẽ thiết kế ({len(mandatory_equip)} mục): "
                + ", ".join(mandatory_equip)
                + "."
            )
    if status == STATUS_REQUIRED:
        warnings.append(REQUIRED_SIGNATURE_WARNING)
    if status == STATUS_INSUFFICIENT:
        warnings.append(basis["summary"])
    if floor_area > 0 and floors > 0 and total > 0 and abs(total - floor_area * floors) > 10:
        warnings.append(AREA_MISMATCH_WARNING + " Đây là cảnh báo đối chiếu; công trình có tầng giật cấp có thể có chênh lệch hợp lệ.")
    return {
        "warnings": warnings,
        "checklist": checklist,
        "isSubjectToAppraisal": status == STATUS_REQUIRED,
        "appraisalReason": basis["summary"],
        "appraisalBasis": basis,
        "buildingCategory": basis["category"],
    }


def get_local_fallback_response(project: Dict[str, Any]) -> Dict[str, Any]:
    """Phản hồi dự phòng khi Gemini không dùng được — 'reply' TỰ CHỨA tóm tắt
    (không "hứa" nội dung nằm ở nơi khác), kết luận lấy từ cùng nguồn
    `appraisalBasis` như mọi nơi khác trên giao diện."""
    result = evaluate_appraisal(project)
    basis = result["appraisalBasis"]
    non_compliant = [c["criteria"] for c in result["checklist"] if c["result"] == "Không đạt"]
    subject_text = {
        STATUS_REQUIRED: "thuộc ngưỡng sàng lọc thẩm định thiết kế PCCC",
        STATUS_NOT_REQUIRED: "dưới ngưỡng danh mục đã xét; cần kiểm tra phạm vi áp dụng",
        STATUS_INSUFFICIENT: "CHƯA ĐỦ THÔNG SỐ để kết luận thẩm duyệt",
    }[basis["status"]]

    summary_lines = [
        "⚠️ Hệ thống AI (Gemini) hiện không phản hồi được — có thể do chưa cấu hình GEMINI_API_KEY, hết hạn "
        "mức sử dụng, hoặc dịch vụ Google đang gián đoạn. Hệ thống đã TỰ ĐỘNG chuyển sang bộ luật cứng "
        "(rules engine nội bộ, không cần AI) để bạn vẫn có kết quả rà soát ngay lập tức:",
        "",
        f"• Kết luận: công trình {subject_text}.",
        f"• Lý do: {basis['summary']}",
    ]
    if non_compliant:
        summary_lines.append(f"• {len(non_compliant)} hạng mục CHƯA ĐẠT: {', '.join(non_compliant)}.")
    else:
        summary_lines.append("• Chưa có bằng chứng để chấm đạt/không đạt các hạng mục kỹ thuật.")
    summary_lines.append("• Xem đầy đủ 17 hạng mục kèm giải trình chi tiết trong bảng bên dưới/panel thông số dự án.")
    summary_lines.append(
        "Lưu ý: kết quả trên chỉ dựa vào công thức cố định, CHƯA có phân tích ngữ cảnh sâu như khi AI hoạt "
        "động bình thường — khuyến nghị thử lại sau hoặc liên hệ quản trị viên kiểm tra cấu hình dịch vụ AI."
    )

    return {
        "reply": "\n".join(summary_lines),
        "warnings": result["warnings"],
        "isSubjectToAppraisal": result["isSubjectToAppraisal"],
        "appraisalReason": result["appraisalReason"],
        "checklist": result["checklist"],
        "extractedProjectInfo": project,
    }


def get_rag_context_for_project(project: Dict[str, Any], document_database: List[Dict[str, Any]]) -> str:
    query_words: List[str] = []

    project_type = (project.get("type") or "").lower()
    if project_type:
        if any(k in project_type for k in ("karaoke", "vũ trường", "hát")):
            query_words += ["karaoke", "thông tư 147", "147/2020"]
        elif any(k in project_type for k in ("gara", "ô tô")):
            query_words += ["gara", "quy chuẩn 13", "qcvn 13:2018"]
        elif any(k in project_type for k in ("kho", "giá đỡ", "kệ")):
            query_words += ["nhà kho", "kho chứa", "giá đỡ", "kệ cao", "ngăn cháy"]
        elif any(k in project_type for k in ("chợ", "thương mại", "siêu thị")):
            query_words += ["chợ", "bảng h.5", "tổng diện tích", "trung tâm thương mại"]
        elif any(k in project_type for k in ("hỗn hợp", "kinh doanh", "văn phòng")):
            query_words += ["hỗn hợp", "f1.4", "kinh doanh", "tường ngăn cháy"]

    query_words += ["qcvn 06", "qcvn 10", "nghị định 105", "phụ lục iii"]

    matched_docs = []
    for d in document_database:
        text_to_search = f"{d.get('code', '')} {d.get('title', '')} {d.get('content', '')}".lower()
        if any(word in text_to_search for word in query_words):
            matched_docs.append(d)

    if matched_docs:
        return "\n\n".join(
            f"[TÀI LIỆU CỐT LÕI: {d.get('code')} - {d.get('title')}]\n{d.get('content')}"
            for d in matched_docs[:4]
        )

    return "Không tìm thấy tài liệu phù hợp trực tiếp, ưu tiên áp dụng QCVN 06:2022 và QCVN 10:2025."


def get_prior_projects_context(
    project: Dict[str, Any],
    chat_sessions: List[Dict[str, Any]],
    current_session_id: Optional[str] = None,
) -> str:
    scored = []
    for s in chat_sessions:
        if s.get("id") == current_session_id:
            continue
        sp = s.get("projectInfo")
        if not sp or not s.get("checklist"):
            continue

        score = 0
        if sp.get("type") == project.get("type"):
            score += 30
        if sp.get("floors") == project.get("floors"):
            score += 20
        diff_area = abs((sp.get("totalFloorArea") or 0) - (project.get("totalFloorArea") or 0))
        if diff_area < 50:
            score += 25
        elif diff_area < 200:
            score += 15
        if sp.get("fireRating") == project.get("fireRating"):
            score += 15
        if sp.get("basements") == project.get("basements"):
            score += 10

        if score >= 30:
            scored.append((score, s))

    scored.sort(key=lambda x: x[0], reverse=True)
    similar = [s for _, s in scored[:3]]

    if not similar:
        return "Không có dự án tương đồng nào trong lịch sử trước đây để đối chiếu học hỏi."

    context = (
        "DƯỚI ĐÂY LÀ CÁC CÔNG TRÌNH TƯƠNG ĐỒNG ĐÃ ĐƯỢC KIỂM TRA TRONG LỊCH SỬ (HỆ THỐNG CẦN HỌC HỎI CÁC "
        "THÔNG SỐ VÀ KẾT QUẢ ĐÃ DUYỆT ĐỂ KIỂM TRA NHANH HƠN VÀ ĐỒNG NHẤT KHÔNG CẦN TÍNH TOÁN LẠI TỪ ĐẦU):\n"
    )
    for idx, entry in enumerate(similar):
        sp = entry.get("projectInfo", {})
        context += f"\n[Mẫu Học tập {idx + 1}]"
        context += f"\n- Tên công trình trước: {sp.get('name')}"
        context += (
            f"\n- Quy mô: {sp.get('floors')} tầng nổi, {sp.get('basements')} tầng hầm, "
            f"diện tích sàn: {sp.get('floorArea')} m2, tổng diện tích: {sp.get('totalFloorArea')} m2."
        )
        context += f"\n- Loại hình: {sp.get('type')}, Bậc chịu lửa: {sp.get('fireRating')}"
        context += f"\n- Thẩm duyệt Công an bắt buộc: {'Bắt buộc' if entry.get('isSubjectToAppraisal') else 'Không bắt buộc'}"
        context += f"\n- Lý do thẩm duyệt: {entry.get('appraisalReason')}"

        checklist = entry.get("checklist")
        if checklist:
            non_compliant = ", ".join(c["criteria"] for c in checklist if c.get("result") == "Không đạt")
            compliant = ", ".join(c["criteria"] for c in checklist if c.get("result") == "Đạt")
            context += f"\n- Các mục ĐẠT của công trình trước: {compliant or 'Không'}"
            context += f"\n- Các mục KHÔNG ĐẠT của công trình trước: {non_compliant or 'Không'}"
        context += "\n"

    return context


def evaluate_components(project: Dict[str, Any]) -> Dict[str, Any]:
    """Independent parameters and rules per building; never sum into a fictitious house."""
    from app.appraisal_basis import RULES_VERSION, SOURCE_URL
    results = []
    checklist, warnings = [], []
    for component in project["components"]:
        result = evaluate_appraisal(component)
        results.append({"id": component["id"], "name": component["name"], **result})
        for row in result["checklist"]:
            checklist.append({**row, "stt": len(checklist) + 2, "componentId": component["id"],
                              "componentName": component["name"], "criteria": f"{component['name']} — {row['criteria']}"})
        warnings.extend(f"{component['name']}: {w}" for w in result["warnings"])
    statuses = [r["appraisalBasis"]["status"] for r in results]
    complete = project.get("componentsComplete") is True
    shared, concurrent = project.get("sharedSystems"), project.get("concurrentDesign")
    required = STATUS_REQUIRED in statuses
    uncertain = STATUS_INSUFFICIENT in statuses or not complete
    if required and shared is not False and concurrent is not False:
        uncertain = True
        warnings.append("Cần xác nhận thiết kế đồng thời và dùng chung hệ thống báo cháy/chữa cháy. Ghi chú Phụ lục III có thể yêu cầu thẩm định nội dung hệ thống chung của hạng mục dưới ngưỡng.")
    if required and shared is True and concurrent is True:
        shared_text = "Thuộc phạm vi thẩm định nội dung hệ thống dùng chung theo ghi chú Phụ lục III vì thiết kế đồng thời và dùng chung hệ thống báo cháy/chữa cháy với hạng mục thuộc diện. Ngưỡng riêng của nhà không thay đổi."
        for r in results:
            if r["appraisalBasis"]["status"] == STATUS_NOT_REQUIRED:
                r["sharedSystemScope"] = {"status": "required", "reason": shared_text}
                r["appraisalBasis"]["sharedSystemScope"] = r["sharedSystemScope"]
                r["appraisalBasis"]["summary"] += " " + shared_text
                r["appraisalBasis"]["conclusion"] += " " + shared_text
                for row in checklist:
                    if row.get("componentId") == r["id"] and row["result"] == "Dưới ngưỡng danh mục":
                        row["note"] += " " + shared_text
    status = STATUS_REQUIRED if required else STATUS_INSUFFICIENT if uncertain else STATUS_NOT_REQUIRED
    if not complete:
        warnings.append("Chưa xác nhận danh sách hạng mục đầy đủ; không được kết luận miễn cho toàn dự án.")
    lines = [f"{r['name']} ({r['appraisalBasis']['categoryLabel']}): {r['appraisalBasis']['summary']} {r['appraisalBasis']['legalText']}" for r in results]
    headline = "Có hạng mục thuộc ngưỡng danh mục." if required else "Chưa đủ căn cứ kết luận toàn dự án." if uncertain else "Các hạng mục đã khai báo dưới ngưỡng danh mục; không phải miễn mọi thủ tục."
    summary = headline + "\n" + "\n".join(lines)
    basis = {"status": status, "category": "multi_component", "categoryLabel": "Dự án nhiều hạng mục",
        "categoryEvidence": f"{len(results)} hạng mục độc lập đã khai báo", "ruleMode": "manual_review",
        "thresholdSource": "statutory", "legalText": "Phụ lục III Nghị định 347/2026/NĐ-CP; xét riêng từng nhà, không cộng diện tích thành một nhà. Phạm vi hệ thống dùng chung cần rà soát theo ghi chú Phụ lục.",
        "thresholds": [], "triggeredBy": [r["id"] for r in results if r["appraisalBasis"]["status"] == STATUS_REQUIRED],
        "missingFields": ["componentsComplete"] if not complete else [], "summary": summary, "conclusion": summary,
        "actualScale": f"{len(results)} hạng mục; không gộp quy mô", "componentResults": results,
        "rulesVersion": RULES_VERSION, "sourceUrl": SOURCE_URL}
    checklist.insert(0, {"stt": 1, "category": "Tổng hợp phạm vi dự án", "criteria": "Tổng hợp phạm vi dự án",
        "requirement": "Rà soát từng nhà và phạm vi hệ thống dùng chung; không gộp quy mô.",
        "result": "Thuộc diện thẩm định" if required else "Cần xem xét" if uncertain else "Dưới ngưỡng danh mục",
        "note": summary, "reference": "Phụ lục III Nghị định 347/2026/NĐ-CP"})
    return {"warnings": list(dict.fromkeys(warnings)), "checklist": checklist,
        "isSubjectToAppraisal": required, "appraisalReason": summary, "appraisalBasis": basis, "buildingCategory": "multi_component"}
