import React, { useState, useEffect } from "react";
import { AppLayout } from "./layouts/AppLayout";
import { AppSidebar } from "./layouts/AppSidebar";
import { AppHeader } from "./layouts/AppHeader";
import { MobileBottomNav } from "./layouts/MobileBottomNav";
import { ChatView } from "./features/chat/components/ChatView";
import { ComplianceChecklistView } from "./features/compliance/components/ComplianceChecklistView";
import { LegalBasisTabWrapper } from "./features/compliance/components/LegalBasisTabWrapper";
import { AreaWarningBanner } from "./features/compliance/components/AreaWarningBanner";
import { ProjectSpecsDrawer } from "./features/project-specs/components/ProjectSpecsDrawer";
import { AppModals } from "./components/AppModals";
import { Login } from "./components/Login";
import { DevToolsWarningOverlay } from "./components/DevToolsWarningOverlay";
import { BootstrapLoadingScreen } from "./components/BootstrapLoadingScreen";
import { useAppAuth } from "./hooks/useAppAuth";
import { useAppSessions } from "./hooks/useAppSessions";
import { useAppDocuments } from "./hooks/useAppDocuments";
import { useAppExport } from "./hooks/useAppExport";
import { useProjectWarnings } from "./hooks/useProjectWarnings";
import { useTheme } from "./hooks/useTheme";
import { ActiveTab, EMPTY_PROJECT, ProjectInfo, DocumentItem } from "./types";
import { apiFetch, verifySession } from "./lib/api";
import { onRealtime, startRealtime, stopRealtime } from "./lib/realtime";

export default function App() {
  const [errorMessage, setErrorMessage] = useState("");
  const { theme, toggleTheme } = useTheme();
  const { currentUser, authChecked, isDevToolsOpen, handleLogout } = useAppAuth();
  const sessionCtrl = useAppSessions(setErrorMessage);
  const docCtrl = useAppDocuments(setErrorMessage);
  const exportCtrl = useAppExport(
    sessionCtrl.activeSession,
    sessionCtrl.revisionHeaders,
    setErrorMessage,
    sessionCtrl.waitReadyForExport
  );

  const [activeTab, setActiveTab] = useState<ActiveTab>("chat");
  const [isSidebarOpen, setIsSidebarOpen] = useState(true);
  const [isSpecsDrawerOpen, setIsSpecsDrawerOpen] = useState(false);
  const [isBlueprintModalOpen, setIsBlueprintModalOpen] = useState(false);
  const [isDocumentsModalOpen, setIsDocumentsModalOpen] = useState(false);
  const [isInspectionLogOpen, setIsInspectionLogOpen] = useState(false);
  const [isUserManagementOpen, setIsUserManagementOpen] = useState(false);
  const [citationDoc, setCitationDoc] = useState<DocumentItem | null>(null);

  const handleOpenCitation = async (code: string) => {
    const cleanCode = code.trim().toLowerCase();
    const found = docCtrl.documents.find(
      (d) =>
        d.code.toLowerCase().includes(cleanCode) ||
        cleanCode.includes(d.code.toLowerCase()) ||
        d.title.toLowerCase().includes(cleanCode)
    );
    if (found) {
      setCitationDoc(found);
      return;
    }
    try {
      const res = await apiFetch(`/api/documents/search?q=${encodeURIComponent(code)}`);
      if (res.ok) {
        const results = await res.json();
        if (results.length > 0) {
          setCitationDoc(results[0]);
          return;
        }
      }
    } catch {
      // ignore
    }
    setCitationDoc({
      id: "citation-" + code.replace(/[^a-zA-Z0-9]/g, "_"),
      code: code,
      title: `Văn bản quy phạm [${code}]`,
      type: "QCVN",
      link: ""
    });
  };

  useEffect(() => {
    if (authChecked && currentUser) {
      sessionCtrl.fetchSessions();
      docCtrl.fetchDocuments();
    }
  }, [authChecked, currentUser]);

  // Realtime: giữ kết nối SSE khi đã đăng nhập; tự đồng bộ văn bản, hồ sơ, tài khoản.
  useEffect(() => {
    if (!authChecked || !currentUser) return;
    startRealtime();
    const off = onRealtime((evt) => {
      if (evt.topic === "documents" || evt.topic === "resync") docCtrl.fetchDocuments();
      if (evt.topic === "sessions" || evt.topic === "resync") sessionCtrl.applyRemoteChange(evt);
      if (evt.topic === "users" && evt.actorId !== currentUser.id) {
        // Tài khoản hiện tại có thể vừa bị khoá/đổi quyền: kiểm tra lại phiên.
        // apiFetch tự phát "pccc:unauthorized" nếu máy chủ trả 401.
        void verifySession();
      }
    });
    return () => {
      off();
      stopRealtime();
    };
  }, [authChecked, currentUser?.id]);

  const activeProject = sessionCtrl.activeSession?.projectInfo || EMPTY_PROJECT;
  const effectiveReviewState = sessionCtrl.hasLocalDraft ? "draft" : sessionCtrl.activeSession?.reviewState || "draft";
  const effectiveChecklist = sessionCtrl.hasLocalDraft ? [] : sessionCtrl.activeSession?.checklist || [];
  const { hasAreaContradiction, warnings } = useProjectWarnings(sessionCtrl.activeSession, activeProject, effectiveReviewState);

  // Tương thích với bộ test đồng bộ hóa (app_sync_test.tsx)
  (globalThis as Record<string, unknown>).sidebarProps = {
    project: activeProject,
    onUpdateProject: sessionCtrl.updateProject,
    onDraftChange: sessionCtrl.markDraft,
    activeSessionId: sessionCtrl.activeSessionId,
    onSelectSession: sessionCtrl.setActiveSessionId,
  };
  (globalThis as Record<string, unknown>).mainProps = {
    projectInfo: activeProject,
    reviewState: effectiveReviewState,
    checklist: effectiveChecklist,
    messages: sessionCtrl.activeSession?.messages || [],
    isPending: sessionCtrl.isPending,
    onTriggerAppraisal: sessionCtrl.triggerAppraisal,
    onSendMessage: sessionCtrl.sendMessage,
    onCancelPending: sessionCtrl.cancelPending,
    onExportReport: exportCtrl.handleExportDocx,
    onExportReportPdf: exportCtrl.handleExportPdf,
  };

  const handleApplyOcr = async (extracted: Partial<ProjectInfo>) => {
    await sessionCtrl.updateProject(extracted);
    setIsBlueprintModalOpen(false);
  };

  if (!authChecked) {
    return <BootstrapLoadingScreen onRetry={() => window.location.reload()} />;
  }
  if (!currentUser) return <Login onLogin={() => window.location.reload()} />;

  const sessionList = sessionCtrl.sessions.map((s) => ({ id: s.id, title: s.projectInfo.name || s.title, updatedAt: s.updatedAt }));

  return (
    <>
      {isDevToolsOpen && <DevToolsWarningOverlay />}
      {errorMessage && (
        <div className="fixed top-3 left-1/2 -translate-x-1/2 z-50 max-w-lg w-[92%] bg-red-50 border border-red-300 text-red-700 text-xs font-semibold rounded-xl shadow-lg px-4 py-2.5 flex items-center justify-between gap-2">
          <span>{errorMessage}</span>
          <button type="button" onClick={() => setErrorMessage("")} className="text-red-500 hover:text-red-700 font-bold p-1">×</button>
        </div>
      )}

      <AppLayout
        isSidebarOpen={isSidebarOpen}
        onCloseSidebarMobile={() => setIsSidebarOpen(false)}
        sidebar={
          <AppSidebar
            isOpen={isSidebarOpen}
            onToggle={() => setIsSidebarOpen(!isSidebarOpen)}
            sessions={sessionList}
            activeSessionId={sessionCtrl.activeSessionId}
            onSelectSession={sessionCtrl.setActiveSessionId}
            onCreateSession={sessionCtrl.createSession}
            onDeleteSession={sessionCtrl.deleteSession}
            onRenameSession={sessionCtrl.renameSession}
            onLoadOlderSessions={sessionCtrl.hasMoreSessions ? sessionCtrl.fetchSessions : undefined}
            loadingHistory={sessionCtrl.loadingHistory}
            currentUser={currentUser}
            onOpenDocuments={() => setIsDocumentsModalOpen(true)}
            onOpenInspectionLog={() => setIsInspectionLogOpen(true)}
            onOpenUserManagement={() => setIsUserManagementOpen(true)}
            onLogout={handleLogout}
            disabled={sessionCtrl.isPending}
          />
        }
        header={
          <AppHeader
            onToggleSidebar={() => setIsSidebarOpen(!isSidebarOpen)}
            project={activeProject}
            reviewState={effectiveReviewState}
            activeTab={activeTab}
            onChangeTab={setActiveTab}
            onOpenSpecsDrawer={() => setIsSpecsDrawerOpen(true)}
            onOpenOcrUpload={() => setIsBlueprintModalOpen(true)}
            onTriggerAppraisal={sessionCtrl.triggerAppraisal}
            isPending={sessionCtrl.isPending}
            hasAreaContradiction={hasAreaContradiction}
            hasChecklist={!!sessionCtrl.activeSession?.checklist?.length}
            theme={theme}
            onToggleTheme={toggleTheme}
            onExportDocx={exportCtrl.handleExportDocx}
            onExportPdf={exportCtrl.handleExportPdf}
            onExportJson={exportCtrl.handleExportJson}
            isExportingDocx={exportCtrl.isExportingDocx}
            isExportingPdf={exportCtrl.isExportingPdf}
            isExportingJson={exportCtrl.isExportingJson}
            currentUser={currentUser}
          />
        }
        warningBanner={<AreaWarningBanner warnings={warnings} />}
        activeTab={activeTab}
        chatContent={<ChatView messages={sessionCtrl.activeSession?.messages || []} isPending={sessionCtrl.isPending} onSendMessage={sessionCtrl.sendMessage} onCancelPending={sessionCtrl.cancelPending} onOpenOcrUpload={() => setIsBlueprintModalOpen(true)} onOpenCitation={handleOpenCitation} />}
        checklistContent={<ComplianceChecklistView checklist={sessionCtrl.hasLocalDraft ? [] : sessionCtrl.activeSession?.checklist || []} />}
        verdictContent={<LegalBasisTabWrapper appraisalBasis={sessionCtrl.hasLocalDraft ? null : sessionCtrl.activeSession?.appraisalBasis} isSubjectToAppraisal={sessionCtrl.activeSession?.isSubjectToAppraisal ?? false} appraisalReason={sessionCtrl.hasLocalDraft ? "Chưa kiểm duyệt các thông số mới." : sessionCtrl.activeSession?.appraisalReason || ""} checklist={sessionCtrl.hasLocalDraft ? [] : sessionCtrl.activeSession?.checklist || []} projectInfo={activeProject} isPending={sessionCtrl.isPending} onTriggerAppraisal={sessionCtrl.triggerAppraisal} />}
        specsDrawer={<ProjectSpecsDrawer isOpen={isSpecsDrawerOpen} onClose={() => setIsSpecsDrawerOpen(false)} project={activeProject} onUpdateProject={sessionCtrl.updateProject} onDraftChange={sessionCtrl.markDraft} onTriggerAppraisal={sessionCtrl.triggerAppraisal} onReloadSession={sessionCtrl.reloadActiveSession} isPending={sessionCtrl.isPending} isSaving={sessionCtrl.isSaving} hasLocalDraft={sessionCtrl.hasLocalDraft} />}
        mobileBottomNav={<MobileBottomNav activeTab={activeTab} onChangeTab={setActiveTab} checklistCount={sessionCtrl.activeSession?.checklist?.length || 0} />}
        modals={<AppModals isBlueprintOpen={isBlueprintModalOpen} onCloseBlueprint={() => setIsBlueprintModalOpen(false)} sessionId={sessionCtrl.activeSessionId} onApplyOcr={handleApplyOcr} isDocumentsOpen={isDocumentsModalOpen} onCloseDocuments={() => setIsDocumentsModalOpen(false)} documents={docCtrl.documents} onUploadDocument={docCtrl.uploadDocuments} onDeleteDocument={docCtrl.deleteDocument} onResetDocuments={docCtrl.resetDocuments} onDownloadDocument={docCtrl.downloadDocument} isInspectionLogOpen={isInspectionLogOpen} onCloseInspectionLog={() => setIsInspectionLogOpen(false)} isUserManagementOpen={isUserManagementOpen} onCloseUserManagement={() => setIsUserManagementOpen(false)} currentUser={currentUser} onLogout={handleLogout} citationDoc={citationDoc} onCloseCitation={() => setCitationDoc(null)} />}
      />
    </>
  );
}
