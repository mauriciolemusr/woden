'use client';

import React from 'react';
import { useKeyboardNavContext } from '@/hooks/KeyboardNavProvider';
import { KEYBOARD_SHORTCUTS } from '@/hooks/useKeyboardNav';

/**
 * HelpOverlay - Keyboard shortcuts help overlay (triggered by ?)
 */
export function HelpOverlay() {
  const { state, closeHelp } = useKeyboardNavContext();

  if (!state.isHelpOpen) return null;

  return (
    <div
      className="fixed inset-0 bg-terminal-bg/95 z-50 flex items-center justify-center p-8"
      onClick={closeHelp}
    >
      <div
        className="max-w-3xl w-full max-h-full overflow-auto bg-terminal-bg border-2 border-terminal-green p-6"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between mb-6 pb-4 border-b border-terminal-border">
          <h2 className="text-terminal-green text-xl font-bold">
            KEYBOARD SHORTCUTS
          </h2>
          <span className="text-terminal-text-dim text-sm">
            Press <kbd className="kbd">?</kbd> or <kbd className="kbd">Esc</kbd> to close
          </span>
        </div>

        {/* Shortcuts Grid */}
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
          {/* Navigation */}
          <div>
            <h3 className="text-terminal-amber text-sm font-semibold uppercase mb-3">
              Navigation
            </h3>
            <div className="space-y-2">
              {KEYBOARD_SHORTCUTS.navigation.map((shortcut) => (
                <div key={shortcut.key} className="flex items-start gap-3">
                  <kbd className="kbd min-w-[60px] text-center">{shortcut.key}</kbd>
                  <span className="text-terminal-text text-sm">{shortcut.description}</span>
                </div>
              ))}
            </div>
          </div>

          {/* Actions */}
          <div>
            <h3 className="text-terminal-amber text-sm font-semibold uppercase mb-3">
              Actions
            </h3>
            <div className="space-y-2">
              {KEYBOARD_SHORTCUTS.actions.map((shortcut) => (
                <div key={shortcut.key} className="flex items-start gap-3">
                  <kbd className="kbd min-w-[60px] text-center">{shortcut.key}</kbd>
                  <span className="text-terminal-text text-sm">{shortcut.description}</span>
                </div>
              ))}
            </div>
          </div>

          {/* Modes */}
          <div>
            <h3 className="text-terminal-amber text-sm font-semibold uppercase mb-3">
              Modes
            </h3>
            <div className="space-y-2">
              {KEYBOARD_SHORTCUTS.modes.map((shortcut) => (
                <div key={shortcut.key} className="flex items-start gap-3">
                  <kbd className="kbd min-w-[60px] text-center">{shortcut.key}</kbd>
                  <span className="text-terminal-text text-sm">{shortcut.description}</span>
                </div>
              ))}
            </div>
          </div>
        </div>

        {/* Command Mode Help */}
        <div className="mt-6 pt-4 border-t border-terminal-border">
          <h3 className="text-terminal-amber text-sm font-semibold uppercase mb-3">
            Command Mode (:)
          </h3>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-2 text-sm">
            <span className="text-terminal-green">:q</span>
            <span className="text-terminal-green">:help</span>
            <span className="text-terminal-green">:refresh</span>
            <span className="text-terminal-green">:clear</span>
            <span className="text-terminal-green">:cmd</span>
            <span className="text-terminal-green">:intel</span>
            <span className="text-terminal-green">:sys</span>
            <span className="text-terminal-green">:conf</span>
            <span className="text-terminal-green">:chat</span>
            <span className="text-terminal-green">:c</span>
          </div>
        </div>

        {/* Footer */}
        <div className="mt-6 pt-4 border-t border-terminal-border text-center text-terminal-text-dim text-xs">
          WODEN Trading Terminal - vim keys enabled
        </div>
      </div>
    </div>
  );
}

export default HelpOverlay;
