'use client';

/**
 * KeyboardNavProvider - React context provider for keyboard navigation
 *
 * Wraps the application and provides keyboard navigation state and controls
 * to all child components.
 */

import React, { createContext, useContext, ReactNode, useMemo, useCallback, useState } from 'react';
import { useKeyboardNav, UseKeyboardNavReturn, KeyboardNavHandlers, TAB_ROUTES, KEYBOARD_SHORTCUTS, KeyboardMode } from './useKeyboardNav';

interface KeyboardNavContextValue extends UseKeyboardNavReturn {
  registerHandlers: (handlers: KeyboardNavHandlers) => void;
  unregisterHandlers: () => void;
  setInputMode: (active: boolean) => void;
  currentTab: number;
}

const KeyboardNavContext = createContext<KeyboardNavContextValue | null>(null);

interface KeyboardNavProviderProps {
  children: ReactNode;
  enabled?: boolean;
}

export function KeyboardNavProvider({ children, enabled = true }: KeyboardNavProviderProps) {
  const [handlers, setHandlers] = useState<KeyboardNavHandlers>({});
  const [currentTab, setCurrentTab] = useState(1);

  const keyboardNav = useKeyboardNav({
    enabled,
    handlers: {
      ...handlers,
      onNavigate: (path) => {
        // Determine current tab number from path
        const tabEntry = Object.entries(TAB_ROUTES).find(([_, route]) => route.path === path);
        if (tabEntry) {
          setCurrentTab(parseInt(tabEntry[0]));
        }
        handlers.onNavigate?.(path);
      },
    },
  });

  const registerHandlers = useCallback((newHandlers: KeyboardNavHandlers) => {
    setHandlers(prev => ({ ...prev, ...newHandlers }));
  }, []);

  const unregisterHandlers = useCallback(() => {
    setHandlers({});
  }, []);

  const setInputMode = useCallback((active: boolean) => {
    keyboardNav.setMode(active ? 'input' : 'normal');
  }, [keyboardNav]);

  const value = useMemo(() => ({
    ...keyboardNav,
    registerHandlers,
    unregisterHandlers,
    setInputMode,
    currentTab,
  }), [keyboardNav, registerHandlers, unregisterHandlers, setInputMode, currentTab]);

  return (
    <KeyboardNavContext.Provider value={value}>
      {children}
    </KeyboardNavContext.Provider>
  );
}

export function useKeyboardNavContext() {
  const context = useContext(KeyboardNavContext);
  if (!context) {
    throw new Error('useKeyboardNavContext must be used within a KeyboardNavProvider');
  }
  return context;
}

export { TAB_ROUTES, KEYBOARD_SHORTCUTS };
export type { KeyboardMode };
