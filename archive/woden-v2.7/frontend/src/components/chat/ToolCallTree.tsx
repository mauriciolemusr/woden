'use client';

import { useState, useRef, useEffect } from 'react';
import type { ToolCall } from '@/stores/chatStore';
import { MimirVerdictCard } from './MimirVerdictCard';

function ChevronIcon({ open }: { open: boolean }) {
  return (
    <svg
      className={`w-3.5 h-3.5 transition-transform duration-200 ${open ? 'rotate-90' : ''}`}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <polyline points="9 18 15 12 9 6" />
    </svg>
  );
}

function StatusIcon({ status }: { status: ToolCall['status'] }) {
  if (status === 'running') {
    return (
      <svg className="w-3 h-3 animate-spin text-woden-accent" viewBox="0 0 24 24" fill="none">
        <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="3" />
        <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8v4a4 4 0 00-4 4H4z" />
      </svg>
    );
  }
  if (status === 'error') {
    return <span className="text-woden-loss text-xs">&#x2717;</span>;
  }
  return <span className="text-woden-profit text-xs">&#x2713;</span>;
}

function ToolCallItem({ toolCall }: { toolCall: ToolCall }) {
  const elapsed = toolCall.completedAt
    ? `${((toolCall.completedAt - toolCall.startedAt) / 1000).toFixed(1)}s`
    : null;

  return (
    <div className="flex items-start gap-2 py-1">
      <div className="mt-0.5">
        <StatusIcon status={toolCall.status} />
      </div>
      <div className="min-w-0 flex-1">
        <div className="flex items-baseline gap-2">
          <span className="text-woden-text font-medium">{toolCall.name}</span>
          {elapsed && (
            <span className="text-woden-muted font-tabular">{elapsed}</span>
          )}
        </div>
        {toolCall.inputSummary && (
          <p className="text-woden-muted truncate">{toolCall.inputSummary}</p>
        )}
        {toolCall.resultSummary && (
          <p className="text-woden-muted/70 truncate">{toolCall.resultSummary}</p>
        )}
      </div>
    </div>
  );
}

interface ToolCallTreeProps {
  toolCalls: ToolCall[];
}

export function ToolCallTree({ toolCalls }: ToolCallTreeProps) {
  if (toolCalls.length === 0) return null;

  const allComplete = toolCalls.every((tc) => tc.status !== 'running');
  const [isOpen, setIsOpen] = useState(!allComplete);
  const contentRef = useRef<HTMLDivElement>(null);
  const [contentHeight, setContentHeight] = useState<number | undefined>(undefined);

  // Expand while tools are running
  useEffect(() => {
    if (!allComplete) setIsOpen(true);
  }, [allComplete]);

  // Measure content height for smooth animation
  useEffect(() => {
    if (contentRef.current) {
      setContentHeight(contentRef.current.scrollHeight);
    }
  }, [toolCalls, isOpen]);

  const errorCount = toolCalls.filter((tc) => tc.status === 'error').length;

  return (
    <div className="mt-2 border-t border-woden-border/30 pt-2 text-xs">
      <button
        onClick={() => setIsOpen(!isOpen)}
        className="flex items-center gap-1.5 text-woden-muted hover:text-woden-text transition-colors w-full text-left"
      >
        <ChevronIcon open={isOpen} />
        <span>
          {toolCalls.length} tool{toolCalls.length !== 1 ? 's' : ''} used
        </span>
        {errorCount > 0 && (
          <span className="text-woden-loss">
            ({errorCount} error{errorCount !== 1 ? 's' : ''})
          </span>
        )}
      </button>

      <div
        className="overflow-hidden transition-[max-height] duration-200 ease-in-out"
        style={{ maxHeight: isOpen ? (contentHeight ?? 'none') : 0 }}
      >
        <div ref={contentRef} className="pl-5 pt-1 space-y-0.5">
          {toolCalls.map((tc) =>
            tc.name === 'consult_mimir' ? (
              <MimirVerdictCard key={tc.id} toolCall={tc} />
            ) : (
              <ToolCallItem key={tc.id} toolCall={tc} />
            )
          )}
        </div>
      </div>
    </div>
  );
}

export default ToolCallTree;
