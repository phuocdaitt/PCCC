import React from "react";
import { Ruler } from "lucide-react";
import { ProjectInfo } from "../../../types";

interface SpecsScaleFieldsProps {
  localType?: string;
  localFloors: string | number;
  setLocalFloors: (val: string | number) => void;
  localBasements: string | number;
  setLocalBasements: (val: string | number) => void;
  localHeight?: string | number;
  setLocalHeight?: (val: string | number) => void;
  localPcccHeight: string | number;
  setLocalPcccHeight: (val: string | number) => void;
  localFloorArea: string | number;
  setLocalFloorArea: (val: string | number) => void;
  localTotalFloorArea: string | number;
  setLocalTotalFloorArea: (val: string | number) => void;
  localVolume?: string | number;
  setLocalVolume?: (val: string | number) => void;
  localFireRating: string;
  setLocalFireRating: (val: string) => void;
  localCommDetails: string;
  setLocalCommDetails: (val: string) => void;
  localStorageRackHeight?: string | number;
  setLocalStorageRackHeight?: (val: string | number) => void;
  localWarehouseGoodsType?: string;
  setLocalWarehouseGoodsType?: (val: string) => void;
  localCommercialAreaRatio?: string | number;
  setLocalCommercialAreaRatio?: (val: string | number) => void;
  onCommitField: (field: keyof ProjectInfo, val: unknown) => void;
}

const FIRE_RATINGS = ["Bậc I", "Bậc II", "Bậc III", "Bậc IV", "Bậc V"];

interface ScaleInputProps {
  id: string;
  label: string;
  hint?: string;
  value: string | number;
  placeholder: string;
  max: number;
  step?: string;
  onChange: (val: string | number) => void;
  onBlur: () => void;
}

const ScaleInput: React.FC<ScaleInputProps> = ({ id, label, hint, value, placeholder, max, step, onChange, onBlur }) => (
  <div>
    <label htmlFor={id} className="block text-[11px] font-bold text-slate-600 dark:text-slate-400 mb-1">{label}</label>
    <input
      id={id}
      type="number"
      min="0"
      max={max}
      step={step}
      value={value}
      onFocus={(e) => e.target.select()}
      onChange={(e) => onChange(e.target.value === "" ? "" : Math.min(max, Math.max(0, Number(e.target.value))))}
      onBlur={onBlur}
      placeholder={placeholder}
      className="w-full px-3 py-2 bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-xl focus:bg-white dark:focus:bg-slate-800 focus:border-brand-orange outline-none font-medium text-slate-900 dark:text-slate-100"
    />
    {hint && <p className="text-[10px] text-slate-400 dark:text-slate-500 mt-0.5 leading-tight">{hint}</p>}
  </div>
);

export const SpecsScaleFields: React.FC<SpecsScaleFieldsProps> = ({
  localType = "", localFloors, setLocalFloors, localBasements, setLocalBasements,
  localHeight = "", setLocalHeight, localPcccHeight, setLocalPcccHeight,
  localFloorArea, setLocalFloorArea, localTotalFloorArea, setLocalTotalFloorArea,
  localVolume = "", setLocalVolume, localFireRating, setLocalFireRating,
  localCommDetails, setLocalCommDetails,
  localStorageRackHeight = "", setLocalStorageRackHeight,
  localWarehouseGoodsType = "", setLocalWarehouseGoodsType,
  localCommercialAreaRatio = "", setLocalCommercialAreaRatio,
  onCommitField,
}) => {
  const isWarehouse = /kho/i.test(localType);
  const isMixedResidential = /kết hợp kinh doanh|shophouse/i.test(localType);

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300">
        <Ruler className="w-4 h-4 text-brand-orange" />
        <span>Quy mô kiến trúc &amp; PCCC</span>
      </div>

      <div className="grid grid-cols-2 gap-2 text-xs">
        <ScaleInput id="spec-floors" label="Số tầng nổi" value={localFloors} placeholder="4" max={200} onChange={setLocalFloors} onBlur={() => onCommitField("floors", Number(localFloors) || 0)} />
        <ScaleInput id="spec-basements" label="Số tầng hầm" value={localBasements} placeholder="0" max={20} onChange={setLocalBasements} onBlur={() => onCommitField("basements", Number(localBasements) || 0)} />
        <ScaleInput id="spec-height" label="Chiều cao đỉnh mái (m)" hint="Chiều cao xây dựng thực tế" value={localHeight} placeholder="13.5" max={1000} step="0.1" onChange={(val) => setLocalHeight?.(val)} onBlur={() => onCommitField("height", Number(localHeight) || 0)} />
        <ScaleInput id="spec-pccc-height" label="Chiều cao PCCC (m)" hint="Nhà 1 tầng không hầm = 0 m" value={localPcccHeight} placeholder="0" max={1000} step="0.1" onChange={setLocalPcccHeight} onBlur={() => onCommitField("pcccHeight", Number(localPcccHeight) || 0)} />
        <ScaleInput id="spec-volume" label="Khối tích (m³)" hint="Để trống nếu chưa có" value={localVolume} placeholder="1500" max={1000000000} step="any" onChange={(val) => setLocalVolume?.(val)} onBlur={() => onCommitField("volume", localVolume === "" ? null : Number(localVolume))} />

        <div>
          <label htmlFor="spec-fire-rating" className="block text-[11px] font-bold text-slate-600 dark:text-slate-400 mb-1">Bậc chịu lửa</label>
          <select
            id="spec-fire-rating"
            value={localFireRating}
            onChange={(e) => { setLocalFireRating(e.target.value); onCommitField("fireRating", e.target.value); }}
            className="w-full px-3 py-2 bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-xl focus:bg-white dark:focus:bg-slate-800 focus:border-brand-orange outline-none font-medium text-slate-900 dark:text-slate-100"
          >
            <option value="">Chưa lựa chọn</option>
            {FIRE_RATINGS.map((r) => (<option key={r} value={r}>{r}</option>))}
          </select>
        </div>

        <ScaleInput id="spec-floor-area" label="Diện tích sàn (m²)" value={localFloorArea} placeholder="100" max={1000000} step="any" onChange={setLocalFloorArea} onBlur={() => onCommitField("floorArea", Number(localFloorArea) || 0)} />
        <ScaleInput id="spec-total-floor-area" label="Tổng DT sàn (m²)" value={localTotalFloorArea} placeholder="400" max={10000000} step="any" onChange={setLocalTotalFloorArea} onBlur={() => onCommitField("totalFloorArea", Number(localTotalFloorArea) || 0)} />
      </div>

      {isWarehouse && (
        <div className="p-3 rounded-xl bg-orange-50/50 dark:bg-orange-950/20 border border-orange-200/80 dark:border-orange-900/50 space-y-2.5 text-xs">
          <p className="text-[11px] font-bold uppercase tracking-wide text-orange-800 dark:text-orange-300">
            Thông số đặc thù nhà kho (QCVN 10:2025 / TCVN 14496)
          </p>
          <div>
            <label htmlFor="spec-warehouse-goods-type" className="block text-[11px] font-bold text-slate-600 dark:text-slate-400 mb-1">
              Nhóm hàng hóa lưu trữ
            </label>
            <select
              id="spec-warehouse-goods-type"
              value={localWarehouseGoodsType}
              onChange={(e) => {
                setLocalWarehouseGoodsType?.(e.target.value);
                onCommitField("warehouseGoodsType", e.target.value);
              }}
              className="w-full px-3 py-2 bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-xl focus:border-brand-orange outline-none font-medium text-slate-900 dark:text-slate-100"
            >
              <option value="">Chưa xác định</option>
              <option value="grain_agri">Nông sản dạng hạt / đóng bao (lúa gạo...)</option>
              <option value="combustible">Hàng hóa dễ cháy thông thường</option>
              <option value="non_combustible">Vật liệu không cháy</option>
            </select>
          </div>
          <ScaleInput
            id="spec-storage-rack-height"
            label="Chiều cao xếp giá đỡ kệ (m)"
            hint="Nhập 0 nếu không xếp kệ cao (TCVN 14496 áp dụng khi > 5,5 m)"
            value={localStorageRackHeight}
            placeholder="0"
            max={100}
            step="0.1"
            onChange={(val) => setLocalStorageRackHeight?.(val)}
            onBlur={() =>
              onCommitField(
                "storageRackHeight",
                localStorageRackHeight === "" ? null : Number(localStorageRackHeight)
              )
            }
          />
        </div>
      )}

      {isMixedResidential && (
        <div className="p-3 rounded-xl bg-blue-50/50 dark:bg-blue-950/20 border border-blue-200/80 dark:border-blue-900/50 space-y-2 text-xs">
          <ScaleInput
            id="spec-commercial-area-ratio"
            label="Tỷ lệ diện tích sàn kinh doanh (%)"
            hint="VD: <= 70% hay > 70% để xác định ngưỡng QCVN 10:2025 & NĐ 347/2026"
            value={localCommercialAreaRatio}
            placeholder="50"
            max={100}
            step="1"
            onChange={(val) => setLocalCommercialAreaRatio?.(val)}
            onBlur={() =>
              onCommitField(
                "commercialAreaRatio",
                localCommercialAreaRatio === "" ? null : Number(localCommercialAreaRatio)
              )
            }
          />
        </div>
      )}

      <div>
        <label htmlFor="spec-comm-details" className="block text-[11px] font-bold text-slate-600 dark:text-slate-400 mb-1">Chi tiết kinh doanh / công năng bổ trợ</label>
        <input
          id="spec-comm-details"
          type="text"
          value={localCommDetails}
          onFocus={(e) => e.target.select()}
          onChange={(e) => setLocalCommDetails(e.target.value)}
          onBlur={() => onCommitField("commercialDetails", localCommDetails)}
          placeholder="Ví dụ: Tầng 1 văn phòng, tầng 2-4 căn hộ"
          className="w-full px-3 py-2 bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-xl focus:bg-white dark:focus:bg-slate-800 focus:border-brand-orange outline-none font-medium text-slate-900 dark:text-slate-100 text-xs"
        />
      </div>
    </div>
  );
};
