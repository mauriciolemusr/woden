'use client';

import React from 'react';
import { useUIStore } from '@/stores/uiStore';
import { ChatWindow } from '@/components/chat/ChatWindow';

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
        sidebar-container
        ${isSidebarCollapsed ? 'sidebar-collapsed' : 'sidebar-expanded'}
      `}
      style={{
        '--sidebar-width': `${sidebarWidth}px`,
        width: isSidebarCollapsed ? 0 : sidebarWidth,
      } as React.CSSProperties}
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

      {/* Chat Window */}
      <div className="flex-1 flex flex-col min-h-0 overflow-hidden">
        <ChatWindow />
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
          sidebar-toggle-btn
        "
        title={isSidebarCollapsed ? 'Expand sidebar (Ctrl+B)' : 'Collapse sidebar (Ctrl+B)'}
        aria-label={isSidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
      >
        {isSidebarCollapsed ? '»' : '« COLLAPSE'}
      </button>

      <style jsx>{`
        .sidebar-container {
          transition: width 0.3s cubic-bezier(0.4, 0, 0.2, 1),
                      opacity 0.2s ease-in-out,
                      transform 0.3s cubic-bezier(0.4, 0, 0.2, 1);
          will-change: width, opacity, transform;
          transform-origin: left center;
        }

        .sidebar-collapsed {
          opacity: 0;
          transform: translateX(-10px);
          overflow: hidden;
          pointer-events: none;
        }

        .sidebar-expanded {
          opacity: 1;
          transform: translateX(0);
        }

        .sidebar-toggle-btn {
          white-space: nowrap;
        }

        /* Smooth content fade during collapse */
        .sidebar-collapsed :global(*) {
          opacity: 0;
          transition: opacity 0.15s ease-out;
        }

        .sidebar-expanded :global(*) {
          opacity: 1;
          transition: opacity 0.2s ease-in 0.1s;
        }
      `}</style>
    </aside>
  );
}

export default Sidebar;
