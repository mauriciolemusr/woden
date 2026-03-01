'use client';

import { useState } from 'react';
import type { ToolCall } from '@/stores/chatStore';

interface MimirVerdict {
  verdict: string;
  conviction: number;
  summary: string;
  tools_called?: string[];
  evidence?: Record<string, string>;
  usage?: { input_tokens?: number; output_tokens?: number; total_tokens?: number };
  elapsed_seconds?: number;
  error?: boolean;
  skipped?: boolean;
}

function parseVerdict(resultSummary: string | undefined): MimirVerdict | null {
  if (!resultSummary) return null;
  try {
    return JSON.parse(resultSummary);
  } catch {
    // Fallback: try to extract verdict fields from string via regex
    const verdictMatch = resultSummary.match(/verdict["\s:]+(\w+)/i);
    const convictionMatch = resultSummary.match(/conviction["\s:]+([0-9.]+)/i);
    const summaryMatch = resultSummary.match(/summary["\s:]+["']?([^"'\n]+)/i);
    if (verdictMatch) {
      return {
        verdict: verdictMatch[1],
        conviction: convictionMatch ? parseFloat(convictionMatch[1]) : 0.5,
        summary: summaryMatch ? summaryMatch[1] : resultSummary.slice(0, 200),
      };
    }
    // Last resort: display raw text as summary
    return {
      verdict: 'UNKNOWN',
      conviction: 0.5,
      summary: resultSummary.slice(0, 300),
    };
  }
}

function VerdictBadge({ verdict, conviction }: { verdict: string; conviction: number }) {
  const colors: Record<string, string> = {
    PASS: 'bg-emerald-500/20 text-emerald-400 border-emerald-500/30',
    CAUTION: 'bg-amber-500/20 text-amber-400 border-amber-500/30',
    FAIL: 'bg-red-500/20 text-red-400 border-red-500/30',
  };
  const emojis: Record<string, string> = {
    PASS: '\u2705',
    CAUTION: '\u26a0\ufe0f',
    FAIL: '\u274c',
  };

  const colorClass = colors[verdict.toUpperCase()] || colors.CAUTION;
  const emoji = emojis[verdict.toUpperCase()] || '\u2753';

  return (
    <div className="flex items-center gap-2">
      <span className={`px-2 py-0.5 rounded border text-xs font-semibold ${colorClass}`}>
        {emoji} {verdict.toUpperCase()}
      </span>
      <span className="text-woden-muted text-xs font-tabular">({conviction.toFixed(2)})</span>
    </div>
  );
}

function ChevronIcon({ open }: { open: boolean }) {
  return (
    <svg
      className={`w-3 h-3 transition-transform duration-200 ${open ? 'rotate-90' : ''}`}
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

interface MimirVerdictCardProps {
  toolCall: ToolCall;
}

export function MimirVerdictCard({ toolCall }: MimirVerdictCardProps) {
  const [toolsExpanded, setToolsExpanded] = useState(false);
  const verdict = parseVerdict(toolCall.resultSummary);

  // Running state — pulsing indicator
  if (toolCall.status === 'running') {
    return (
      <div className="my-2 rounded-lg border border-mimir/40 bg-mimir/5 p-3">
        <div className="flex items-center gap-2">
          <span className="text-sm animate-pulse">{'\U0001f52e'}</span>
          <span className="text-mimir text-sm font-medium animate-pulse">
            Mimir is verifying...
          </span>
        </div>
      </div>
    );
  }

  // Error or couldn't parse
  if (!verdict) {
    return (
      <div className="my-2 rounded-lg border border-mimir/40 bg-mimir/5 p-3">
        <div className="flex items-center justify-between">
          <span className="text-mimir text-sm font-medium">{'\U0001f52e'} Mimir</span>
          <span className="text-woden-muted text-xs">Could not parse verdict</span>
        </div>
        {toolCall.resultSummary && (
          <p className="text-woden-muted text-xs mt-2 break-words">
            {toolCall.resultSummary.slice(0, 300)}
          </p>
        )}
      </div>
    );
  }

  const toolCount = verdict.tools_called?.length || 0;
  const elapsed = toolCall.completedAt && toolCall.startedAt
    ? `${((toolCall.completedAt - toolCall.startedAt) / 1000).toFixed(1)}s`
    : verdict.elapsed_seconds
      ? `${verdict.elapsed_seconds}s`
      : null;

  return (
    <div className="my-2 rounded-lg border border-mimir/40 bg-mimir/5 p-3">
      {/* Header */}
      <div className="flex items-center justify-between mb-2">
        <div className="flex items-center gap-2">
          <span className="text-sm">{'\U0001f52e'}</span>
          <span className="text-mimir text-sm font-semibold">Mimir</span>
          {elapsed && <span className="text-woden-muted text-xs">{elapsed}</span>}
        </div>
        <VerdictBadge verdict={verdict.verdict} conviction={verdict.conviction} />
      </div>

      {/* Summary */}
      <p className="text-woden-text text-sm leading-relaxed">{verdict.summary}</p>

      {/* Tools checked (collapsible) */}
      {toolCount > 0 && (
        <div className="mt-2 pt-2 border-t border-mimir/20">
          <button
            onClick={() => setToolsExpanded(!toolsExpanded)}
            className="flex items-center gap-1.5 text-woden-muted hover:text-woden-text transition-colors text-xs"
          >
            <ChevronIcon open={toolsExpanded} />
            <span>{toolCount} tool{toolCount !== 1 ? 's' : ''} checked</span>
          </button>
          {toolsExpanded && verdict.tools_called && (
            <div className="mt-1 pl-5 text-xs text-woden-muted space-y-0.5">
              {verdict.tools_called.map((name, i) => (
                <div key={i} className="flex items-center gap-1.5">
                  <span className="text-mimir/60">{'\u2022'}</span>
                  <span>{name}</span>
                  {verdict.evidence?.[name] && (
                    <span className="text-woden-muted/50 truncate max-w-[250px]">
                      {' \u2014 '}{verdict.evidence[name]}
                    </span>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Skipped / error indicators */}
      {verdict.skipped && (
        <p className="text-amber-400/70 text-xs mt-2">Budget limit — verification skipped</p>
      )}
      {verdict.error && (
        <p className="text-woden-loss/70 text-xs mt-2">Verification encountered an error</p>
      )}
    </div>
  );
}

export default MimirVerdictCard;
