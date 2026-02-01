'use client';

import React from 'react';
import { useKeyboardNavContext } from '@/hooks/KeyboardNavProvider';

/**
 * CommandLine - vim-style command line display for command/search modes
 */
export function CommandLine() {
  const { state } = useKeyboardNavContext();

  if (state.mode !== 'command' && state.mode !== 'search') {
    return null;
  }

  return (
    <div className="fixed bottom-0 left-0 right-0 bg-terminal-bg border-t border-terminal-green p-2 z-50">
      <div className="flex items-center font-mono">
        <span className="text-terminal-amber font-bold">
          {state.mode === 'command' ? ':' : '/'}
        </span>
        <span className="text-terminal-text ml-1">
          {state.mode === 'command' ? state.commandBuffer : state.searchQuery}
        </span>
        <span className="text-terminal-green animate-pulse ml-0.5">|</span>
      </div>
    </div>
  );
}

export default CommandLine;
