import React from "react";
import { CheckCircle2, XCircle, AlertCircle, HelpCircle, Info, ShieldAlert } from "lucide-react";
import { ChecklistItem } from "../../../types";

interface ChecklistResultBadgeProps {
  result: ChecklistItem["result"] | string;
}

export const ChecklistResultBadge: React.FC<ChecklistResultBadgeProps> = ({ result }) => {
  const text = String(result);
  if (text === "Đạt") {
    return (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-bold bg-emerald-50 text-emerald-700 border border-emerald-200">
        <CheckCircle2 className="w-3 h-3 text-emerald-600 shrink-0" />
        Đạt
      </span>
    );
  }
  if (text === "Không đạt") {
    return (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-bold bg-red-50 text-red-700 border border-red-200">
        <XCircle className="w-3 h-3 text-red-600 shrink-0" />
        Không đạt
      </span>
    );
  }
  if (
    text === "Thuộc diện thẩm định" ||
    text === "Bắt buộc trang bị" ||
    text === "Bắt buộc thực hiện"
  ) {
    return (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-bold bg-orange-50 text-orange-800 border border-orange-200">
        <ShieldAlert className="w-3 h-3 text-orange-600 shrink-0" />
        {text}
      </span>
    );
  }
  if (text === "Không bắt buộc" || text === "Dưới ngưỡng danh mục") {
    return (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-bold bg-slate-100 text-slate-600 border border-slate-200">
        <HelpCircle className="w-3 h-3 text-slate-400 shrink-0" />
        {text}
      </span>
    );
  }
  if (text === "Lưu ý vận hành") {
    return (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-bold bg-sky-50 text-sky-800 border border-sky-200">
        <Info className="w-3 h-3 text-sky-600 shrink-0" />
        {text}
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-bold bg-amber-50 text-amber-700 border border-amber-200">
      <AlertCircle className="w-3 h-3 text-amber-600 shrink-0" />
      {text}
    </span>
  );
};

