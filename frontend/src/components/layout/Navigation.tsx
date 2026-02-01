'use client';

/**
 * Navigation - Terminal-style tab navigation with keyboard shortcut indicators
 *
 * Displays navigation tabs with number key shortcuts (1-7).
 * Keyboard shortcuts: 1-7 for direct tab access, h/l for prev/next tab.
 */

import React from 'react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { TAB_ROUTES } from '@/hooks/useKeyboardNav';

interface NavTabProps {
  number: number;
  name: string;
  path: string;
  isActive: boolean;
}

function NavTab({ number, name, path, isActive }: NavTabProps) {
  return (
    <Link
      href={path}
      className={`nav-tab ${isActive ? 'nav-tab-active' : ''}`}
    >
      <span className="nav-tab-number">[{number}]</span>
      <span className="nav-tab-name">{name}</span>
    </Link>
  );
}

export function Navigation() {
  const pathname = usePathname();

  return (
    <nav className="terminal-navigation">
      <div className="nav-tabs">
        {Object.entries(TAB_ROUTES).map(([num, route]) => (
          <NavTab
            key={num}
            number={parseInt(num)}
            name={route.name}
            path={route.path}
            isActive={pathname === route.path}
          />
        ))}
        <span className="nav-help-hint">
          <span className="nav-help-key">[?]</span>
          <span className="nav-help-text">HELP</span>
        </span>
      </div>
      <style jsx>{`
        .terminal-navigation {
          background-color: var(--bg-secondary, #111111);
          border-bottom: 1px solid var(--border-color, #333333);
          padding: 0 1rem;
        }

        .nav-tabs {
          display: flex;
          align-items: center;
          gap: 0.25rem;
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.875rem;
        }

        :global(.nav-tab) {
          display: flex;
          align-items: center;
          padding: 0.5rem 0.75rem;
          color: var(--text-primary, #e0e0e0);
          text-decoration: none;
          border-bottom: 2px solid transparent;
          transition: all 0.15s ease;
        }

        :global(.nav-tab:hover) {
          color: var(--terminal-green, #00ff41);
          background-color: rgba(0, 255, 65, 0.05);
        }

        :global(.nav-tab-active) {
          color: var(--terminal-green, #00ff41);
          border-bottom-color: var(--terminal-green, #00ff41);
        }

        :global(.nav-tab-number) {
          color: var(--terminal-amber, #ffb000);
          margin-right: 0.25rem;
          font-weight: 600;
        }

        :global(.nav-tab-active .nav-tab-number) {
          color: var(--terminal-green, #00ff41);
        }

        :global(.nav-tab-name) {
          font-weight: 500;
        }

        .nav-help-hint {
          margin-left: auto;
          display: flex;
          align-items: center;
          color: var(--text-primary, #e0e0e0);
          opacity: 0.7;
        }

        .nav-help-key {
          color: var(--terminal-amber, #ffb000);
          margin-right: 0.25rem;
        }

        .nav-help-text {
          font-size: 0.75rem;
        }
      `}</style>
    </nav>
  );
}

export default Navigation;
