'use client';

import React, { useState, useEffect } from 'react';
import { useUIStore } from '@/stores/uiStore';

/**
 * Header - Terminal header with title, mode indicator, and real-time clock
 *
 * Layout:
 * WODEN TRADING TERMINAL v1.0.0                              [SUPERVISED] 09:42:31 EST
 *
 * Features:
 * - Title with version number
 * - Trading mode indicator [SUPERVISED/PAPER/LIVE] with color coding
 * - Real-time clock in EST timezone
 */
export function Header() {
  const [currentTime, setCurrentTime] = useState<string>('');
  const tradingMode = useUIStore((state) => state.tradingMode);

  useEffect(() => {
    const updateTime = () => {
      const now = new Date();
      // Format time in EST timezone
      const estTime = now.toLocaleTimeString('en-US', {
        timeZone: 'America/New_York',
        hour12: false,
        hour: '2-digit',
        minute: '2-digit',
        second: '2-digit',
      });
      setCurrentTime(estTime);
    };

    updateTime();
    const interval = setInterval(updateTime, 1000);
    return () => clearInterval(interval);
  }, []);

  const getModeColor = (): string => {
    switch (tradingMode) {
      case 'LIVE':
        return 'text-terminal-loss border-terminal-loss bg-terminal-loss/10';
      case 'PAPER':
        return 'text-terminal-amber border-terminal-amber bg-terminal-amber/10';
      case 'SUPERVISED':
      default:
        return 'text-terminal-green border-terminal-green bg-terminal-green/10';
    }
  };

  const getModeLabel = (): string => {
    switch (tradingMode) {
      case 'LIVE':
        return 'LIVE';
      case 'PAPER':
        return 'PAPER';
      case 'SUPERVISED':
      default:
        return 'SUPERVISED';
    }
  };

  return (
    <header className="flex items-center justify-between px-4 py-2 bg-terminal-bg-secondary">
      {/* Left: Title and Version */}
      <div className="flex items-center gap-3">
        <h1 className="text-terminal-green font-bold tracking-wider text-base">
          WODEN TRADING TERMINAL
        </h1>
        <span className="text-terminal-text-dim text-sm">v1.0.0</span>
      </div>

      {/* Right: Mode Indicator + Time */}
      <div className="flex items-center gap-4">
        {/* Trading Mode Badge */}
        <div
          className={`
            px-3 py-0.5
            border
            font-bold
            text-sm
            tracking-wide
            ${getModeColor()}
          `}
        >
          [{getModeLabel()}]
        </div>

        {/* Real-time Clock */}
        <div className="flex items-center gap-2 font-mono tabular-nums">
          <span className="text-terminal-text text-sm">{currentTime}</span>
          <span className="text-terminal-text-dim text-xs">EST</span>
        </div>
      </div>
    </header>
  );
}

export default Header;
