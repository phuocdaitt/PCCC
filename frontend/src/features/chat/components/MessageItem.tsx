import React, { useState } from "react";
import { Flame, User, Copy, Check, BookOpen } from "lucide-react";
import { ChatMessage } from "../../../types";
import { ChatCitationBadge } from "./ChatCitationBadge";

interface MessageItemProps {
  message: ChatMessage;
  onOpenCitation?: (code: string) => void;
}

const CITATION_REGEX = /\[([A-Za-z0-9À-ỹĐđ/:.\-()\s,]{3,80})\]/g;
const BOLD_WRAPPED_CITATION_REGEX = /\*\*(\[[A-Za-z0-9À-ỹĐđ/:.\-()\s,]{3,80}\])\*\*/g;
const LEGAL_CODE_REGEX = /^(?:QCVN|TCVN|QC|NĐ|ND|TT|Luật|Nghị định|Thông tư|Quy chuẩn|Tiêu chuẩn|\d{1,4}\/\d{4}\/)/i;

function isLegalDocumentCitation(code: string): boolean {
  const trimmed = code.trim();
  const low = trimmed.toLowerCase();
  if (!trimmed || low === "mã văn bản" || low === "ma van ban") return false;
  return LEGAL_CODE_REGEX.test(trimmed);
}

function renderCitationsInSegment(
  segment: string,
  keyPrefix: string,
  onOpenCitation?: (code: string) => void
): React.ReactNode {
  if (!onOpenCitation) return segment;
  const parts: React.ReactNode[] = [];
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  const regex = new RegExp(CITATION_REGEX);

  while ((match = regex.exec(segment)) !== null) {
    const matchStart = match.index;
    const matchEnd = regex.lastIndex;
    const code = match[1].trim();
    if (matchStart > lastIndex) {
      parts.push(segment.substring(lastIndex, matchStart));
    }
    if (!isLegalDocumentCitation(code)) {
      const low = code.toLowerCase();
      if (low === "mã văn bản" || low === "ma van ban") {
        parts.push(match[0]);
      } else {
        parts.push(
          <span
            key={`${keyPrefix}-tag-${matchStart}`}
            className="inline-block px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-200 text-[12px] font-bold mr-1"
          >
            {match[0]}
          </span>
        );
      }
    } else {
      parts.push(
        <ChatCitationBadge
          key={`${keyPrefix}-cit-${matchStart}`}
          code={code}
          onClick={onOpenCitation}
        />
      );
    }
    lastIndex = matchEnd;
  }

  if (lastIndex < segment.length) {
    parts.push(segment.substring(lastIndex));
  }
  return parts.length > 0 ? parts : segment;
}

function renderFormattedText(
  text: string,
  keyPrefix: string,
  onOpenCitation?: (code: string) => void
): React.ReactNode[] {
  const normalized = text.replace(BOLD_WRAPPED_CITATION_REGEX, "$1");
  return normalized.split(/(\*\*[^*]+\*\*|\*(?!\s)[^*\n]+(?<!\s)\*)/g).map((tok, idx) => {
    if (tok.startsWith("**") && tok.endsWith("**") && tok.length > 4) {
      return (
        <strong key={`${keyPrefix}-b-${idx}`} className="font-bold text-slate-900 dark:text-white">
          {renderCitationsInSegment(tok.slice(2, -2), `${keyPrefix}-b-${idx}`, onOpenCitation)}
        </strong>
      );
    }
    if (tok.startsWith("*") && tok.endsWith("*") && tok.length > 2) {
      return (
        <em key={`${keyPrefix}-i-${idx}`} className="italic text-slate-600 dark:text-slate-300">
          {renderCitationsInSegment(tok.slice(1, -1), `${keyPrefix}-i-${idx}`, onOpenCitation)}
        </em>
      );
    }
    return (
      <React.Fragment key={`${keyPrefix}-t-${idx}`}>
        {renderCitationsInSegment(tok, `${keyPrefix}-t-${idx}`, onOpenCitation)}
      </React.Fragment>
    );
  });
}

export const MessageItem: React.FC<MessageItemProps> = React.memo(({ message, onOpenCitation }) => {
  const isAssistant = message.sender === "assistant";
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(message.text);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // Ignore clipboard write failures
    }
  };

  const renderLineWithCitations = (lineText: string, keyPrefix: string) => {
    return renderFormattedText(lineText, keyPrefix, isAssistant ? onOpenCitation : undefined);
  };

  const formattedLines = message.text.split("\n").map((line, index) => {
    const trimmed = line.trim();
    if (!trimmed) return <div key={`empty-${index}`} className="h-2" />;
    if (/^-{3,}$/.test(trimmed)) {
      return <hr key={`hr-${index}`} className="my-2 border-slate-200 dark:border-slate-700" />;
    }
    if (/^#{1,4}\s+/.test(trimmed)) {
      const headingText = trimmed.replace(/^#{1,4}\s+/, "");
      return (
        <p key={`line-${index}`} className="font-bold text-[15px] text-slate-900 dark:text-white pt-1 leading-snug">
          {renderLineWithCitations(headingText, `l-${index}`)}
        </p>
      );
    }
    const isBullet = trimmed.startsWith("- ") || trimmed.startsWith("• ") || trimmed.startsWith("* ");
    const displayLine = trimmed.startsWith("* ") ? `• ${trimmed.slice(2)}` : trimmed;
    return (
      <p
        key={`line-${index}`}
        className={`leading-relaxed text-[14.5px] break-words break-all [overflow-wrap:anywhere] ${
          isBullet ? "pl-3 text-slate-800 dark:text-slate-200 font-medium" : "text-slate-900 dark:text-slate-100"
        }`}
      >
        {renderLineWithCitations(displayLine, `l-${index}`)}
      </p>
    );
  });

  const allCodes = React.useMemo(() => {
    if (!isAssistant) return [];
    const codes = new Set<string>();
    let m: RegExpExecArray | null;
    const reg = new RegExp(CITATION_REGEX);
    while ((m = reg.exec(message.text)) !== null) {
      const c = m[1].trim();
      if (isLegalDocumentCitation(c)) codes.add(c);
    }
    return Array.from(codes);
  }, [message.text, isAssistant]);

  return (
    <div
      className={`group w-full flex gap-3 px-4 py-3 rounded-2xl transition-colors overflow-hidden ${
        isAssistant
          ? "bg-white dark:bg-slate-900 border border-slate-100 dark:border-slate-800 shadow-xs"
          : "bg-slate-100/80 dark:bg-slate-800/80 ml-auto max-w-[85%] self-end"
      }`}
    >
      <div
        className={`w-8 h-8 rounded-xl flex items-center justify-center shrink-0 text-white shadow-xs ${
          isAssistant ? "bg-gradient-to-br from-brand-orange to-orange-600 shadow-brand-orange/20" : "bg-slate-700 dark:bg-slate-600"
        }`}
      >
        {isAssistant ? <Flame className="w-4.5 h-4.5" /> : <User className="w-4.5 h-4.5" />}
      </div>

      <div className="flex-1 min-w-0 space-y-1">
        <div className="flex items-center justify-between gap-2">
          <span className="text-xs font-bold text-slate-700 dark:text-slate-200">
            {isAssistant ? "Trợ lý AI PCCC" : "Cán bộ thẩm duyệt"}
          </span>
          <div className="flex items-center gap-1.5 opacity-0 group-hover:opacity-100 transition-opacity">
            <span className="text-[11px] font-mono text-slate-400 dark:text-slate-400">{message.timestamp}</span>
            <button
              type="button"
              onClick={handleCopy}
              className="p-1 text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 rounded hover:bg-slate-100 dark:hover:bg-slate-800 cursor-pointer"
              title="Sao chép nội dung"
            >
              {copied ? <Check className="w-3.5 h-3.5 text-green-600" /> : <Copy className="w-3.5 h-3.5" />}
            </button>
          </div>
        </div>
        <div className="space-y-1 text-slate-800 dark:text-slate-100 break-words break-all [overflow-wrap:anywhere]">{formattedLines}</div>
        {isAssistant && allCodes.length > 0 && onOpenCitation && (
          <div className="mt-3 pt-2 border-t border-slate-100 dark:border-slate-800/80 flex flex-wrap items-center gap-1.5 text-xs">
            <span className="text-[11.5px] font-bold text-slate-500 dark:text-slate-400 flex items-center gap-1">
              <BookOpen className="w-3.5 h-3.5 text-brand-orange" />
              Nguồn văn bản luật:
            </span>
            {allCodes.map((code) => (
              <ChatCitationBadge key={`footer-${code}`} code={code} onClick={onOpenCitation} />
            ))}
          </div>
        )}
      </div>
    </div>
  );
});

MessageItem.displayName = "MessageItem";
