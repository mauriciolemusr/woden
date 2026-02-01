'use client';

import React, { useEffect, useState } from 'react';
import { Header } from './Header';
import { Navigation } from './Navigation';
import { StatusBar } from './StatusBar';
import { Sidebar } from './Sidebar';
import { useUIStore } from '@/stores/uiStore';

const MOBILE_BREAKPOINT = 768;

interface TerminalFrameProps {
  children: React.ReactNode;
  className?: string;
}

/**
 * TerminalFrame - Main layout wrapper with ASCII-style double border
 *
 * Creates the Bloomberg terminal aesthetic with Unicode box-drawing characters.
 * Full viewport height container that includes:
 * - Header with title, mode indicator, and clock
 * - Navigation tabs with keyboard shortcuts
 * - Content area (scrollable)
 * - StatusBar with mode and help hints
 *
 * ASCII Layout Reference:
 * ╔══════════════════════════════════════════════════════════════════════════════════════╗
 * ║ WODEN TRADING TERMINAL v1.0.0                              [SUPERVISED] 09:42:31 EST ║
 * ╠══════════════════════════════════════════════════════════════════════════════════════╣
 * ║ [1]DASH │ [2]POS │ [3]HIST │ [4]PROP │ [5]STRAT │ [6]CONF │ [7]LOGS │ [?]HELP       ║
 * ╠══════════════════════════════════════════════════════════════════════════════════════╣
 * ║                                    CONTENT AREA                                       ║
 * ╠══════════════════════════════════════════════════════════════════════════════════════╣
 * ║ > READY │ Press [?] for help │ vim keys enabled                                      ║
 * ╚══════════════════════════════════════════════════════════════════════════════════════╝
 */
export function TerminalFrame({ children, className = '' }: TerminalFrameProps) {
  const isSidebarCollapsed = useUIStore((state) => state.isSidebarCollapsed);
  const [isMobile, setIsMobile] = useState(false);

  // Track mobile state for responsive divider
  useEffect(() => {
    const checkMobile = () => {
      setIsMobile(window.innerWidth < MOBILE_BREAKPOINT);
    };
    checkMobile();
    window.addEventListener('resize', checkMobile);
    return () => window.removeEventListener('resize', checkMobile);
  }, []);

  const showDivider = !isSidebarCollapsed && !isMobile;

  return (
    <div
      className={`
        h-screen
        flex flex-col
        bg-terminal-bg
        text-terminal-text
        font-mono
        overflow-hidden
        ${className}
      `}
    >
      {/* Outer frame with double border effect */}
      <div className="flex flex-col flex-1 m-1 relative overflow-hidden terminal-frame">
        {/* Top border with corners */}
        <div className="flex items-center text-terminal-border select-none" aria-hidden="true">
          <span className="text-terminal-green">╔</span>
          <span className="flex-1 border-t-2 border-terminal-border h-0"></span>
          <span className="text-terminal-green">╗</span>
        </div>

        {/* Header section */}
        <div className="flex">
          <span className="text-terminal-border select-none" aria-hidden="true">║</span>
          <div className="flex-1">
            <Header />
          </div>
          <span className="text-terminal-border select-none" aria-hidden="true">║</span>
        </div>

        {/* Header-Navigation separator */}
        <div className="flex items-center text-terminal-border select-none" aria-hidden="true">
          <span className="text-terminal-green">╠</span>
          <span className="flex-1 border-t border-terminal-border h-0"></span>
          <span className="text-terminal-green">╣</span>
        </div>

        {/* Navigation section */}
        <div className="flex">
          <span className="text-terminal-border select-none" aria-hidden="true">║</span>
          <div className="flex-1">
            <Navigation />
          </div>
          <span className="text-terminal-border select-none" aria-hidden="true">║</span>
        </div>

        {/* Navigation-Content separator */}
        <div className="flex items-center text-terminal-border select-none" aria-hidden="true">
          <span className="text-terminal-green">╠</span>
          <span className="flex-1 border-t border-terminal-border h-0"></span>
          <span className="text-terminal-green">╣</span>
        </div>

        {/* Main content area with sidebar */}
        <div className="flex flex-1 min-h-0">
          <span className="text-terminal-border select-none" aria-hidden="true">║</span>

          {/* Sidebar */}
          <Sidebar />

          {/* Vertical divider between sidebar and content */}
          {showDivider && (
            <div className="flex items-stretch text-terminal-border select-none" aria-hidden="true">
              <span className="border-l border-terminal-border"></span>
            </div>
          )}

          {/* Main content */}
          <main className="flex-1 overflow-auto bg-terminal-bg">
            {children}
          </main>
          <span className="text-terminal-border select-none" aria-hidden="true">║</span>
        </div>

        {/* Content-StatusBar separator */}
        <div className="flex items-center text-terminal-border select-none" aria-hidden="true">
          <span className="text-terminal-green">╠</span>
          <span className="flex-1 border-t border-terminal-border h-0"></span>
          <span className="text-terminal-green">╣</span>
        </div>

        {/* StatusBar section */}
        <div className="flex">
          <span className="text-terminal-border select-none" aria-hidden="true">║</span>
          <div className="flex-1">
            <StatusBar />
          </div>
          <span className="text-terminal-border select-none" aria-hidden="true">║</span>
        </div>

        {/* Bottom border with corners */}
        <div className="flex items-center text-terminal-border select-none" aria-hidden="true">
          <span className="text-terminal-green">╚</span>
          <span className="flex-1 border-t-2 border-terminal-border h-0"></span>
          <span className="text-terminal-green">╝</span>
        </div>
      </div>

      <style jsx>{`
        .terminal-frame {
          box-shadow:
            0 0 10px rgba(0, 255, 65, 0.1),
            inset 0 0 20px rgba(0, 0, 0, 0.5);
        }
      `}</style>
    </div>
  );
}

/**
 * TerminalSection - Horizontal section divider with ASCII decoration
 * For use within the content area to create visual separation
 */
export function TerminalSection({
  children,
  title,
  className = ''
}: {
  children: React.ReactNode;
  title?: string;
  className?: string;
}) {
  return (
    <section className={`relative ${className}`}>
      {title && (
        <div className="flex items-center text-terminal-border mb-2">
          <span className="text-terminal-amber mr-2">╔═</span>
          <span className="text-terminal-amber font-bold text-sm tracking-wide">{title}</span>
          <span className="text-terminal-amber ml-2">═</span>
          <span className="flex-1 border-t border-terminal-border ml-1"></span>
        </div>
      )}
      <div className="pl-2">
        {children}
      </div>
    </section>
  );
}

/**
 * TerminalPanel - Bordered panel for grouping content
 */
export function TerminalPanel({
  children,
  title,
  className = '',
}: {
  children: React.ReactNode;
  title?: string;
  className?: string;
}) {
  return (
    <div className={`border border-terminal-border bg-terminal-bg-secondary ${className}`}>
      {title && (
        <div className="px-3 py-1 border-b border-terminal-border bg-terminal-bg">
          <span className="text-terminal-amber font-bold text-sm">{title}</span>
        </div>
      )}
      <div className="p-3">
        {children}
      </div>
    </div>
  );
}

export default TerminalFrame;
