import React, { useState, useRef, useEffect } from "react";
import { ArrowUp, Square, Paperclip, ScanLine } from "lucide-react";

interface ChatInputProps {
  onSendMessage: (text: string) => Promise<boolean> | boolean | void;
  isPending: boolean;
  onCancelPending?: () => void;
  onOpenOcrUpload: () => void;
}

export const ChatInput: React.FC<ChatInputProps> = ({
  onSendMessage,
  isPending,
  onCancelPending,
  onOpenOcrUpload,
}) => {
  const [text, setText] = useState("");
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    if (!isPending) {
      textareaRef.current?.focus();
    }
  }, [isPending]);

  const handleSubmit = async (e?: React.FormEvent) => {
    e?.preventDefault();
    const trimmed = text.trim();
    if (!trimmed || isPending) return;
    const ok = await onSendMessage(trimmed);
    if (ok !== false) {
      setText("");
      if (textareaRef.current) {
        textareaRef.current.style.height = "auto";
      }
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSubmit();
    }
  };

  const handleInput = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    setText(e.target.value);
    e.target.style.height = "auto";
    e.target.style.height = `${Math.min(e.target.scrollHeight, 160)}px`;
  };

  const handlePaste = (e: React.ClipboardEvent<HTMLTextAreaElement>) => {
    const pastedText = e.clipboardData.getData("text");
    if (!pastedText) return;

    // Lấy vị trí con trỏ hiện tại và ghép chuỗi để cập nhật state ngay lập tức (DEF-02)
    const target = e.currentTarget;
    const start = target.selectionStart || 0;
    const end = target.selectionEnd || 0;
    const currentValue = target.value;
    const nextValue = currentValue.substring(0, start) + pastedText + currentValue.substring(end);

    e.preventDefault();
    setText(nextValue);

    // Cập nhật vị trí con trỏ và tự động co giãn chiều cao khung chat ngay khi paste
    requestAnimationFrame(() => {
      if (textareaRef.current) {
        textareaRef.current.selectionStart = textareaRef.current.selectionEnd = start + pastedText.length;
        textareaRef.current.style.height = "auto";
        textareaRef.current.style.height = `${Math.min(textareaRef.current.scrollHeight, 160)}px`;
      }
    });
  };

  return (
    <div className="w-full max-w-4xl mx-auto px-4 pb-4 pt-1">
      <form
        onSubmit={handleSubmit}
        className="relative bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 focus-within:border-brand-orange/60 focus-within:ring-2 focus-within:ring-brand-orange/15 rounded-2xl shadow-sm transition-all"
      >
        <div className="flex items-end gap-2 p-2.5">
          <button
            type="button"
            onClick={onOpenOcrUpload}
            className="p-2 text-slate-500 dark:text-slate-400 hover:text-brand-orange dark:hover:text-brand-orange hover:bg-orange-50/60 dark:hover:bg-slate-800 rounded-xl transition-colors cursor-pointer shrink-0"
            title="Tải bản vẽ PDF / Ảnh để AI tự động bóc tách (OCR)"
          >
            <ScanLine className="w-5 h-5" />
          </button>

          <textarea
            id="chat-textarea"
            ref={textareaRef}
            rows={1}
            value={text}
            readOnly={isPending}
            onChange={handleInput}
            onKeyDown={handleKeyDown}
            onPaste={handlePaste}
            placeholder="Hỏi về quy chuẩn PCCC, quy mô công trình, hoặc yêu cầu thẩm duyệt..."
            className="flex-1 min-w-0 max-h-40 py-1.5 px-2 bg-transparent text-slate-900 dark:text-slate-100 placeholder:text-slate-400 dark:placeholder:text-slate-500 text-sm outline-none resize-none font-sans leading-relaxed break-words break-all [overflow-wrap:anywhere] custom-scrollbar"
          />

          {isPending ? (
            <button
              type="button"
              id="btn-cancel-pending"
              onClick={onCancelPending}
              className="p-2 rounded-xl bg-red-500 hover:bg-red-600 text-white transition-all cursor-pointer shrink-0 shadow-xs"
              title="Dừng tiến trình hiện tại"
            >
              <Square className="w-4 h-4 fill-white" />
            </button>
          ) : (
            <button
              type="submit"
              id="btn-send-message"
              disabled={!text.trim()}
              className="p-2 rounded-xl bg-brand-orange hover:bg-orange-600 disabled:bg-slate-200 dark:disabled:bg-slate-800 disabled:text-slate-400 dark:disabled:text-slate-600 text-white transition-all cursor-pointer disabled:cursor-not-allowed shrink-0 shadow-xs"
              title="Gửi câu hỏi"
            >
              <ArrowUp className="w-4 h-4 stroke-[2.5]" />
            </button>
          )}
        </div>
      </form>

      <p className="text-[11px] text-center text-slate-400 dark:text-slate-500 mt-2 font-mono">
        Hệ thống sàng lọc sơ bộ theo Nghị định 105/2025/NĐ-CP, Nghị định 347/2026/NĐ-CP &amp; QCVN 06:2022/BXD. Cần kỹ sư xác nhận kết quả trước khi nghiệm thu.
      </p>
    </div>
  );
};

