'use client';

import React from 'react';
import { useUIStore } from '@/stores/uiStore';

/**
 * ASCII WODEN logo with Norse runes
 */
const ASCII_LOGO = `██╗    ██╗ ██████╗ ██████╗ ███████╗███╗   ██╗
██║    ██║██╔═══██╗██╔══██╗██╔════╝████╗  ██║
██║ █╗ ██║██║   ██║██║  ██║█████╗  ██╔██╗ ██║
██║███╗██║██║   ██║██║  ██║██╔══╝  ██║╚██╗██║
╚███╔███╔╝╚██████╔╝██████╔╝███████╗██║ ╚████║
 ╚══╝╚══╝  ╚═════╝ ╚═════╝ ╚══════╝╚═╝  ╚═══╝`;

const RUNE_TAGLINE = '        ᚹ ᛟ ᛞ ᛖ ᚾ  ·  TRADING ASSISTANT';

interface SidebarProps {
  children?: React.ReactNode;
}

export function Sidebar({ children }: SidebarProps) {
  const { isSidebarCollapsed, sidebarWidth, toggleSidebar } = useUIStore();

  return (
    <aside
      className={`
        flex flex-col
        bg-terminal-bg
        border-r border-terminal-border
        transition-all duration-300 ease-in-out
        ${isSidebarCollapsed ? 'w-0 overflow-hidden' : ''}
      `}
      style={{ width: isSidebarCollapsed ? 0 : sidebarWidth }}
    >
      {/* ASCII Logo Section */}
      <div className="p-2 border-b border-terminal-border flex-shrink-0">
        <pre
          className="text-terminal-green text-[0.5rem] leading-[0.6rem] font-mono select-none whitespace-pre"
          aria-label="WODEN ASCII Logo"
        >
          {ASCII_LOGO}
        </pre>
        <div
          className="text-terminal-amber text-[0.45rem] leading-tight font-mono select-none mt-1"
          aria-label="Trading Assistant"
        >
          {RUNE_TAGLINE}
        </div>
      </div>

      {/* Sidebar Content (Chat will be injected here) */}
      <div className="flex-1 flex flex-col min-h-0 overflow-hidden">
        {children}
      </div>

      {/* Collapse Toggle Button */}
      <button
        onClick={toggleSidebar}
        className="
          p-2
          text-terminal-text-muted
          hover:text-terminal-green
          hover:bg-terminal-bg-secondary
          border-t border-terminal-border
          text-xs font-mono
          transition-colors
        "
        title={isSidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
        aria-label={isSidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
      >
        {isSidebarCollapsed ? '»' : '« COLLAPSE'}
      </button>
    </aside>
  );
}

export default Sidebar;
