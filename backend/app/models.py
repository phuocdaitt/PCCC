"""Pydantic schemas mirroring the original src/types.ts definitions."""
from __future__ import annotations

from copy import deepcopy
from typing import Any, Dict, List, Optional, Set
from pydantic import BaseModel, Field
from app.schemas_project import BuildingComponent


_GEMINI_FORBIDDEN_SCHEMA_KEYS = frozenset(
    {
        "additionalProperties",
        "additional_properties",
        "default",
        "$defs",
        "$ref",
        "$schema",
        "exclusiveMinimum",
        "exclusiveMaximum",
    }
)


def sanitize_gemini_schema(schema: Dict[str, Any]) -> Dict[str, Any]:
    """Return a deep-copied JSON Schema safe for Gemini Developer API (mldev).

    - Recursively inlines `$defs`/`$ref` references (with cycle protection).
    - Converts nullable `anyOf` unions (`[T, {"type": "null"}]`) to `nullable: True`.
    - Recursively strips unsupported mldev keys (`additionalProperties`, `default`, etc.).
    """
    root = deepcopy(schema)
    defs: Dict[str, Any] = root.pop("$defs", {}) if isinstance(root, dict) else {}

    def _clean(node: Any, seen_refs: Set[str]) -> Any:
        if isinstance(node, list):
            return [_clean(item, seen_refs) for item in node]
        if not isinstance(node, dict):
            return node

        # Resolve $ref by merging target definition with sibling metadata (e.g. description)
        ref = node.get("$ref")
        if isinstance(ref, str):
            ref_name = ref.split("/")[-1]
            if ref_name in defs and ref_name not in seen_refs:
                merged: Dict[str, Any] = deepcopy(defs[ref_name])
                for k, v in node.items():
                    if k != "$ref" and k not in _GEMINI_FORBIDDEN_SCHEMA_KEYS:
                        merged[k] = v
                return _clean(merged, seen_refs | {ref_name})

        # Simplify Pydantic Optional[T] -> anyOf: [T, {"type": "null"}]
        any_of = node.get("anyOf")
        if isinstance(any_of, list):
            non_null = [
                branch for branch in any_of
                if not (isinstance(branch, dict) and branch.get("type") == "null")
            ]
            has_null = len(non_null) < len(any_of)
            if has_null and len(non_null) == 1 and isinstance(non_null[0], dict):
                merged_branch: Dict[str, Any] = deepcopy(non_null[0])
                for k, v in node.items():
                    if k != "anyOf" and k not in _GEMINI_FORBIDDEN_SCHEMA_KEYS:
                        merged_branch.setdefault(k, v)
                merged_branch["nullable"] = True
                return _clean(merged_branch, seen_refs)

        cleaned: Dict[str, Any] = {}
        for k, v in node.items():
            if k in _GEMINI_FORBIDDEN_SCHEMA_KEYS:
                continue
            cleaned[k] = _clean(v, seen_refs)
        return cleaned

    result = _clean(root, set())
    return result if isinstance(result, dict) else {}


class ProjectInfo(BaseModel):
    name: str = "Dự án mới"
    location: str = ""
    investor: str = ""
    designer: str = ""
    stage: str = ""
    type: str = ""
    length: float = 0
    width: float = 0
    height: float = 0
    pcccHeight: float = 0
    floorArea: float = 0
    totalFloorArea: float = 0
    floors: int = 0
    basements: int = 0
    fireRating: str = ""
    commercialDetails: str = ""
    floorFunctions: Optional[List[str]] = None
    basementFunctions: Optional[List[str]] = None
    basementHeights: Optional[List[float]] = None
    basementAreas: Optional[List[float]] = None
    basementFootprints: Optional[List[float]] = None

    class Config:
        extra = "allow"


class DocumentItem(BaseModel):
    id: str
    code: str
    title: str
    type: str  # "LUẬT" | "Nghị định" | "Thông tư" | "QCVN" | "TCVN" | "Khác"
    link: str
    content: Optional[str] = ""
    isCustom: Optional[bool] = False
    uploadedAt: Optional[str] = None


class ChatMessage(BaseModel):
    id: str
    sender: str  # "user" | "assistant"
    text: str
    timestamp: str


class ChecklistItem(BaseModel):
    stt: int
    category: str
    criteria: str
    requirement: str
    result: str
    note: str
    reference: str


class Session(BaseModel):
    id: str
    title: str
    projectInfo: ProjectInfo
    messages: List[ChatMessage] = Field(default_factory=list)
    updatedAt: str
    checklist: Optional[List[ChecklistItem]] = None
    isSubjectToAppraisal: Optional[bool] = None
    appraisalReason: Optional[str] = None
    warnings: Optional[List[str]] = None

    class Config:
        extra = "allow"


# ---------------------------------------------------------------------------
# Structured-output schema used for the Gemini "responseSchema" JSON contract.
# ---------------------------------------------------------------------------

class ChecklistItemAI(BaseModel):
    stt: int = Field(description="STT từ 1 đến 17 đúng theo bảng quy chuẩn kiểm tra.")
    result: str = Field(
        description="Một trong các giá trị: Đạt | Không đạt | Cần bổ sung hồ sơ | "
        "Bắt buộc trang bị | Bắt buộc thực hiện | Không bắt buộc | "
        "Khuyến nghị mạnh | Khuyến nghị | Cần xem xét | Cần đo đạc | Lưu ý vận hành"
    )
    note: str = Field(
        description="Phân tích kĩ thuật sắc sảo, ngắn gọn (tối đa 2 câu) áp dụng riêng cho công trình này."
    )


class ExtractedProjectInfo(BaseModel):
    components: List[BuildingComponent] = Field(description="Tất cả các nhà/hạng mục độc lập; kể cả hồ sơ một nhà phải có một phần tử. Không chứa dòng tổng hợp.")
    volume: Optional[float] = None
    hazardClass: Optional[str] = None
    industrialSubtype: Optional[str] = None
    warehouseGoodsType: Optional[str] = None
    storageRackHeight: Optional[float] = None
    commercialAreaRatio: Optional[float] = None
    name: Optional[str] = None
    location: Optional[str] = None
    investor: Optional[str] = None
    designer: Optional[str] = None
    stage: Optional[str] = None
    type: Optional[str] = None
    length: Optional[float] = None
    width: Optional[float] = None
    height: Optional[float] = None
    pcccHeight: Optional[float] = None
    floorArea: Optional[float] = None
    totalFloorArea: Optional[float] = None
    floors: Optional[int] = None
    basements: Optional[int] = None
    fireRating: Optional[str] = None
    commercialDetails: Optional[str] = None
    floorFunctions: Optional[List[str]] = Field(
        default=None,
        description="Danh sách công năng chi tiết của từng tầng nổi theo thứ tự từ tầng 1 đến tầng cao.",
    )


class DeepAppraisalResponse(BaseModel):
    reply: str = Field(
        description="Tin nhắn trả lời phân tích hướng dẫn cụ thể cho khách hàng dạng markdown, súc tích, cởi mở."
    )
    warnings: List[str] = Field(
        default_factory=list,
        description="Danh sách 1-4 thông báo cảnh báo mâu thuẫn hay thiếu sót dữ liệu kĩ thuật của công trình.",
    )
    isSubjectToAppraisal: bool = Field(
        description="Xác nhận công trình có thuộc đối tượng bắt buộc thực hiện thủ tục thẩm duyệt PCCC Công an hay không."
    )
    appraisalReason: str = Field(
        description="Lý giải chi tiết căn cứ tính pháp lý Nghị định 105 cho việc thuộc hay không thuộc diện thẩm duyệt."
    )
    checklist: List[ChecklistItemAI] = Field(default_factory=list)
    extractedProjectInfo: Optional[ExtractedProjectInfo] = None
