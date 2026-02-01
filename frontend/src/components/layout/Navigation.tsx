'use client';

/**
 * Navigation - Terminal-style tab navigation with keyboard shortcut indicators
 *
 * Layout:
 * [1]DASH │ [2]POS │ [3]HIST │ [4]PROP │ [5]STRAT │ [6]CONF │ [7]LOGS │ [?]HELP
 *
 * Features:
 * - Number key shortcuts (1-7) for direct tab access
 * - Visual pipe separators between tabs
 * - Active tab highlighting in terminal green
 * - Help hint with ? shortcut on the right
 * - h/l for prev/next tab navigation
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
  isLast?: boolean;
}

function NavTab({ number, name, path, isActive, isLast = false }: NavTabProps) {
  return (
    <>
      <Link
        href={path}
        className={`
          flex items-center
          px-2 py-1.5
          transition-colors duration-150
          hover:bg-terminal-green/5
          ${isActive
            ? 'text-terminal-green'
            : 'text-terminal-text hover:text-terminal-green-dim'
          }
        `}
      >
        <span
          className={`
            font-bold mr-0.5
            ${isActive ? 'text-terminal-green' : 'text-terminal-amber'}
          `}
        >
          [{number}]
        </span>
        <span className={`font-medium ${isActive ? 'text-terminal-green' : ''}`}>
          {name}
        </span>
      </Link>
      {!isLast && (
        <span className="text-terminal-border mx-1 select-none" aria-hidden="true">│</span>
      )}
    </>
  );
}

export function Navigation() {
  const pathname = usePathname();
  const tabEntries = Object.entries(TAB_ROUTES);

  return (
    <nav className="bg-terminal-bg-secondary px-2 py-0.5">
      <div className="flex items-center">
        {/* Navigation Tabs */}
        <div className="flex items-center">
          {tabEntries.map(([num, route], index) => (
            <NavTab
              key={num}
              number={parseInt(num)}
              name={route.name}
              path={route.path}
              isActive={pathname === route.path || (pathname === '/' && route.path === '/')}
              isLast={index === tabEntries.length - 1}
            />
          ))}
        </div>

        {/* Separator before help */}
        <span className="text-terminal-border mx-1 select-none" aria-hidden="true">│</span>

        {/* Help Hint */}
        <button
          className="flex items-center px-2 py-1.5 text-terminal-text-dim hover:text-terminal-amber transition-colors"
          onClick={() => {
            // Trigger help overlay via keyboard event
            const event = new KeyboardEvent('keydown', { key: '?' });
            window.dispatchEvent(event);
          }}
          title="Show help overlay"
        >
          <span className="text-terminal-amber font-bold mr-0.5">[?]</span>
          <span className="text-xs">HELP</span>
        </button>

        {/* Spacer to push to right if needed */}
        <div className="flex-1"></div>

        {/* Optional: Connection indicators could go here */}
      </div>
    </nav>
  );
}

export default Navigation;
