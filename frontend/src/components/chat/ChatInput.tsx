'use client';

import { useState, useRef, useCallback, useEffect, type KeyboardEvent } from 'react';
import { useChatStore } from '@/stores/chatStore';

interface ChatInputProps {
  onSend: (content: string) => void;
  disabled?: boolean;
}

export function ChatInput({ onSend, disabled = false }: ChatInputProps) {
  const [value, setValue] = useState('');
  const [history, setHistory] = useState<string[]>([]);
  const [historyIndex, setHistoryIndex] = useState(-1);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const isLoading = useChatStore((s) => s.isLoading);

  const isDisabled = disabled || isLoading;

  // Auto-resize textarea
  const adjustHeight = useCallback(() => {
    const textarea = textareaRef.current;
    if (!textarea) return;
    textarea.style.height = 'auto';
    const maxHeight = 6 * 24; // ~6 lines at 24px line height
    textarea.style.height = `${Math.min(textarea.scrollHeight, maxHeight)}px`;
  }, []);

  useEffect(() => {
    adjustHeight();
  }, [value, adjustHeight]);

  const handleSend = useCallback(() => {
    const trimmed = value.trim();
    if (!trimmed || isDisabled) return;

    onSend(trimmed);
    setHistory((prev) => [...prev, trimmed]);
    setHistoryIndex(-1);
    setValue('');
  }, [value, isDisabled, onSend]);

  const handleKeyDown = useCallback(
    (e: KeyboardEvent<HTMLTextAreaElement>) => {
      // Enter to send, Shift+Enter for newline
      if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault();
        handleSend();
        return;
      }

      // Arrow Up — cycle through history (only when cursor is at start)
      if (e.key === 'ArrowUp' && history.length > 0) {
        const textarea = textareaRef.current;
        if (textarea && textarea.selectionStart === 0 && textarea.selectionEnd === 0) {
          e.preventDefault();
          const newIndex =
            historyIndex === -1
              ? history.length - 1
              : Math.max(0, historyIndex - 1);
          setHistoryIndex(newIndex);
          setValue(history[newIndex]);
        }
      }

      // Arrow Down — cycle forward through history
      if (e.key === 'ArrowDown' && historyIndex !== -1) {
        const textarea = textareaRef.current;
        const atEnd = textarea && textarea.selectionStart === textarea.value.length;
        if (atEnd) {
          e.preventDefault();
          if (historyIndex >= history.length - 1) {
            setHistoryIndex(-1);
            setValue('');
          } else {
            const newIndex = historyIndex + 1;
            setHistoryIndex(newIndex);
            setValue(history[newIndex]);
          }
        }
      }
    },
    [handleSend, history, historyIndex],
  );

  return (
    <div className="flex-shrink-0 border-t border-woden-border bg-woden-bg px-4 py-3">
      <div className="flex items-end gap-2 max-w-4xl mx-auto">
        <div className="flex-1 relative">
          <textarea
            ref={textareaRef}
            value={value}
            onChange={(e) => {
              setValue(e.target.value);
              setHistoryIndex(-1);
            }}
            onKeyDown={handleKeyDown}
            disabled={isDisabled}
            placeholder={isLoading ? 'Woden is thinking...' : 'Message Woden...'}
            rows={1}
            className="w-full resize-none rounded-lg bg-woden-surface border border-woden-border px-4 py-2.5 text-sm text-woden-text placeholder:text-woden-muted focus:outline-none focus:border-woden-accent/50 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
          />
        </div>
        <button
          onClick={handleSend}
          disabled={isDisabled || !value.trim()}
          className="flex-shrink-0 h-10 w-10 rounded-lg bg-woden-accent text-woden-bg flex items-center justify-center hover:bg-woden-accent-dim disabled:opacity-30 disabled:cursor-not-allowed transition-colors"
          aria-label="Send message"
        >
          {isLoading ? (
            <svg
              className="w-4 h-4 animate-spin"
              viewBox="0 0 24 24"
              fill="none"
            >
              <circle
                className="opacity-25"
                cx="12"
                cy="12"
                r="10"
                stroke="currentColor"
                strokeWidth="3"
              />
              <path
                className="opacity-75"
                fill="currentColor"
                d="M4 12a8 8 0 018-8v4a4 4 0 00-4 4H4z"
              />
            </svg>
          ) : (
            <svg
              className="w-4 h-4"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
            >
              <path d="M22 2L11 13" />
              <path d="M22 2L15 22L11 13L2 9L22 2Z" />
            </svg>
          )}
        </button>
      </div>
    </div>
  );
}

export default ChatInput;
