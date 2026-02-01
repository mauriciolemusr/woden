'use client';

/**
 * StatusBar - Terminal-style status bar with mode indicator and keyboard hints
 *
 * Layout:
 * > READY │ Press [?] for help │ vim keys enabled
 *
 * Shows different displays based on mode:
 * - normal: > READY │ Press [?] for help │ vim keys enabled
 * - command: :commandBuffer|
 * - search: /searchQuery|
 * - help: HELP │ Press ? or Esc to close
 * - input: INPUT │ Esc to exit input mode
 */

import React from 'react';
import { useKeyboardNavContext } from '@/hooks/KeyboardNavProvider';

export function StatusBar() {
  const { state } = useKeyboardNavContext();
  const { mode, commandBuffer, searchQuery } = state;

  const getModeDisplay = () => {
    switch (mode) {
      case 'command':
        return (
          <div className="flex items-center">
            <span className="text-terminal-amber font-bold">:</span>
            <span className="text-terminal-text ml-0.5">{commandBuffer}</span>
            <span className="text-terminal-green animate-blink">█</span>
          </div>
        );

      case 'search':
        return (
          <div className="flex items-center">
            <span className="text-terminal-amber font-bold">/</span>
            <span className="text-terminal-text ml-0.5">{searchQuery}</span>
            <span className="text-terminal-green animate-blink">█</span>
          </div>
        );

      case 'help':
        return (
          <div className="flex items-center gap-3">
            <span className="px-2 py-0.5 bg-terminal-amber/20 text-terminal-amber font-bold text-xs">
              HELP
            </span>
            <span className="text-terminal-border">│</span>
            <span className="text-terminal-text-dim text-sm">
              Press <kbd className="kbd">?</kbd> or <kbd className="kbd">Esc</kbd> to close
            </span>
          </div>
        );

      case 'input':
        return (
          <div className="flex items-center gap-3">
            <span className="px-2 py-0.5 bg-terminal-green/20 text-terminal-green font-bold text-xs">
              INPUT
            </span>
            <span className="text-terminal-border">│</span>
            <span className="text-terminal-text-dim text-sm">
              Press <kbd className="kbd">Esc</kbd> to exit input mode
            </span>
          </div>
        );

      case 'normal':
      default:
        return (
          <div className="flex items-center gap-3">
            {/* Ready indicator */}
            <div className="flex items-center gap-1.5">
              <span className="text-terminal-green font-bold">&gt;</span>
              <span className="text-terminal-green font-bold">READY</span>
            </div>

            <span className="text-terminal-border">│</span>

            {/* Help hint */}
            <span className="text-terminal-text-dim text-sm">
              Press <kbd className="kbd">[?]</kbd> for help
            </span>

            <span className="text-terminal-border">│</span>

            {/* Vim mode indicator */}
            <span className="text-terminal-text-dim text-sm">
              vim keys enabled
            </span>
          </div>
        );
    }
  };

  return (
    <footer className="bg-terminal-bg-secondary px-4 py-1.5">
      <div className="flex items-center justify-between">
        {/* Left side: Mode display */}
        <div className="flex items-center">
          {getModeDisplay()}
        </div>

        {/* Right side: Optional status indicators */}
        <div className="flex items-center gap-3 text-terminal-text-dim text-xs">
          {/* Could add connection status, etc. here */}
        </div>
      </div>
    </footer>
  );
}

export default StatusBar;
