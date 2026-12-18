import { useState, useEffect, useCallback } from "react";
import { ProjectInfo } from "../../../types";

interface UseProjectSpecsFormProps {
  project: ProjectInfo;
  onUpdateProject: (info: Partial<ProjectInfo>) => void;
  onDraftChange?: () => void;
}

export function useProjectSpecsForm({
  project,
  onUpdateProject,
  onDraftChange,
}: UseProjectSpecsFormProps) {
  const [localName, setLocalName] = useState(project.name || "");
  const [localInvestor, setLocalInvestor] = useState(project.investor || "");
  const [localLocation, setLocalLocation] = useState(project.location || "");
  const [localType, setLocalType] = useState(project.type || "");
  const [localFloors, setLocalFloors] = useState<string | number>(project.floors ?? "");
  const [localBasements, setLocalBasements] = useState<string | number>(project.basements ?? "");
  const [localHeight, setLocalHeight] = useState<string | number>(project.height ?? "");
  const [localPcccHeight, setLocalPcccHeight] = useState<string | number>(project.pcccHeight ?? "");
  const [localFloorArea, setLocalFloorArea] = useState<string | number>(project.floorArea ?? "");
  const [localTotalFloorArea, setLocalTotalFloorArea] = useState<string | number>(project.totalFloorArea ?? "");
  const [localVolume, setLocalVolume] = useState<string | number>(project.volume ?? "");
  const [localFireRating, setLocalFireRating] = useState(project.fireRating || "");
  const [localCommDetails, setLocalCommDetails] = useState(project.commercialDetails || "");
  const [localStorageRackHeight, setLocalStorageRackHeight] = useState<string | number>(project.storageRackHeight ?? "");
  const [localWarehouseGoodsType, setLocalWarehouseGoodsType] = useState<string>(project.warehouseGoodsType || "");
  const [localCommercialAreaRatio, setLocalCommercialAreaRatio] = useState<string | number>(project.commercialAreaRatio ?? "");

  const [floorFunctions, setFloorFunctions] = useState<string[]>(project.floorFunctions || []);
  const [basementFunctions, setBasementFunctions] = useState<string[]>(project.basementFunctions || []);
  const [basementHeights, setBasementHeights] = useState<number[]>(project.basementHeights || []);
  const [basementAreas, setBasementAreas] = useState<number[]>(project.basementAreas || []);
  const [basementFootprints, setBasementFootprints] = useState<number[]>(project.basementFootprints || []);

  useEffect(() => {
    if (document.activeElement?.id !== "spec-name") setLocalName(project.name || "");
    if (document.activeElement?.id !== "spec-investor") setLocalInvestor(project.investor || "");
    if (document.activeElement?.id !== "spec-location") setLocalLocation(project.location || "");
    if (document.activeElement?.id !== "spec-type") setLocalType(project.type || "");
    if (document.activeElement?.id !== "spec-floors") setLocalFloors(project.floors ?? "");
    if (document.activeElement?.id !== "spec-basements") setLocalBasements(project.basements ?? "");
    if (document.activeElement?.id !== "spec-height") setLocalHeight(project.height ?? "");
    if (document.activeElement?.id !== "spec-pccc-height") setLocalPcccHeight(project.pcccHeight ?? "");
    if (document.activeElement?.id !== "spec-floor-area") setLocalFloorArea(project.floorArea ?? "");
    if (document.activeElement?.id !== "spec-total-floor-area") setLocalTotalFloorArea(project.totalFloorArea ?? "");
    if (document.activeElement?.id !== "spec-volume") setLocalVolume(project.volume ?? "");
    if (document.activeElement?.id !== "spec-fire-rating") setLocalFireRating(project.fireRating || "");
    if (document.activeElement?.id !== "spec-comm-details") setLocalCommDetails(project.commercialDetails || "");
    if (document.activeElement?.id !== "spec-storage-rack-height") setLocalStorageRackHeight(project.storageRackHeight ?? "");
    if (document.activeElement?.id !== "spec-warehouse-goods-type") setLocalWarehouseGoodsType(project.warehouseGoodsType || "");
    if (document.activeElement?.id !== "spec-commercial-area-ratio") setLocalCommercialAreaRatio(project.commercialAreaRatio ?? "");
    setFloorFunctions(project.floorFunctions || []);
    setBasementFunctions(project.basementFunctions || []);
    setBasementHeights(project.basementHeights || []);
    setBasementAreas(project.basementAreas || []);
    setBasementFootprints(project.basementFootprints || []);
  }, [project]);

  const handleCommitField = useCallback(
    (field: keyof ProjectInfo, value: unknown) => {
      if (field === "type") {
        const nextType = String(value ?? "");
        if (String(project.type ?? "") === nextType) return;
        onDraftChange?.();
        setFloorFunctions([]);
        setLocalCommDetails("");
        setLocalStorageRackHeight("");
        setLocalWarehouseGoodsType("");
        setLocalCommercialAreaRatio("");
        onUpdateProject({
          type: nextType,
          floorFunctions: [],
          commercialDetails: "",
          hazardClass: "",
          industrialSubtype: "",
          storageRackHeight: null,
          warehouseGoodsType: "",
          commercialAreaRatio: null,
        });
        return;
      }
      if (field === "floorArea" || field === "totalFloorArea") {
        const fa = field === "floorArea" ? Number(value) || 0 : Number(localFloorArea) || 0;
        const tfa = field === "totalFloorArea" ? Number(value) || 0 : Number(localTotalFloorArea) || 0;
        if (fa === (Number(project.floorArea) || 0) && tfa === (Number(project.totalFloorArea) || 0)) {
          return;
        }
        onDraftChange?.();
        if (fa > 0 && tfa > 0 && tfa < fa) {
          return;
        }
        onUpdateProject({ floorArea: fa, totalFloorArea: tfa });
        return;
      }
      if (field === "volume" || field === "storageRackHeight" || field === "commercialAreaRatio") {
        const normalized = value === "" || value === null || value === undefined ? null : Number(value);
        const current = project[field] ?? null;
        if (current === normalized) return;
        onDraftChange?.();
        onUpdateProject({ [field]: normalized });
        return;
      }
      if (field === "floors" || field === "basements" || field === "height" || field === "pcccHeight") {
        if ((Number(project[field]) || 0) === (Number(value) || 0)) return;
      } else if (String(project[field] ?? "") === String(value ?? "")) {
        return;
      }
      onDraftChange?.();
      onUpdateProject({ [field]: value });
    },
    [localFloorArea, localTotalFloorArea, onDraftChange, onUpdateProject, project]
  );

  const handleFloorFunctionChange = useCallback(
    (index: number, val: string) => {
      onDraftChange?.();
      const next = [...floorFunctions];
      next[index] = val;
      setFloorFunctions(next);
      onUpdateProject({ floorFunctions: next });
    },
    [floorFunctions, onDraftChange, onUpdateProject]
  );

  const handleBasementFieldChange = useCallback(
    (index: number, field: "functions" | "heights" | "areas" | "footprints", val: string | number) => {
      onDraftChange?.();
      if (field === "functions") {
        const next = [...basementFunctions];
        next[index] = String(val);
        setBasementFunctions(next);
        onUpdateProject({ basementFunctions: next });
      } else if (field === "heights") {
        const next = [...basementHeights];
        next[index] = Number(val);
        setBasementHeights(next);
        onUpdateProject({ basementHeights: next });
      } else if (field === "areas") {
        const next = [...basementAreas];
        next[index] = Number(val);
        setBasementAreas(next);
        onUpdateProject({ basementAreas: next });
      } else if (field === "footprints") {
        const next = [...basementFootprints];
        next[index] = Number(val);
        setBasementFootprints(next);
        onUpdateProject({ basementFootprints: next });
      }
    },
    [basementFunctions, basementHeights, basementAreas, basementFootprints, onDraftChange, onUpdateProject]
  );

  return {
    localName,
    setLocalName,
    localInvestor,
    setLocalInvestor,
    localLocation,
    setLocalLocation,
    localType,
    setLocalType,
    localFloors,
    setLocalFloors,
    localBasements,
    setLocalBasements,
    localHeight,
    setLocalHeight,
    localPcccHeight,
    setLocalPcccHeight,
    localFloorArea,
    setLocalFloorArea,
    localTotalFloorArea,
    setLocalTotalFloorArea,
    localVolume,
    setLocalVolume,
    localFireRating,
    setLocalFireRating,
    localCommDetails,
    setLocalCommDetails,
    localStorageRackHeight,
    setLocalStorageRackHeight,
    localWarehouseGoodsType,
    setLocalWarehouseGoodsType,
    localCommercialAreaRatio,
    setLocalCommercialAreaRatio,
    floorFunctions,
    basementFunctions,
    basementHeights,
    basementAreas,
    basementFootprints,
    handleCommitField,
    handleFloorFunctionChange,
    handleBasementFieldChange,
  };
}
