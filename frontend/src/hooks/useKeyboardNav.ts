/**
 * useKeyboardNav - Vim-style keyboard navigation hook for Woden Terminal UI
 *
 * Provides comprehensive keyboard navigation including:
 * - Number keys (1-4) for tab navigation
 * - Vim movement keys (j/k/h/l)
 * - Action shortcuts (y/n for confirm/reject)
 * - Help overlay (?)
 * - Command mode (:)
 * - Search (/)
 */

import { useEffect, useCallback, useState, useRef } from 'react';
import { useRouter } from 'next/navigation';

// Route mapping for number key navigation (consolidated 4-tab layout)
export const TAB_ROUTES = {
  1: { path: '/', name: 'CMD' },
  2: { path: '/intel', name: 'INTEL' },
  3: { path: '/system', name: 'SYS' },
  4: { path: '/config', name: 'CONF' },
} as const;

// Keyboard shortcut definitions
export const KEYBOARD_SHORTCUTS = {
  navigation: [
    { key: '1-4', description: 'Navigate to tab (CMD, INTEL, SYS, CONF)' },
    { key: 'j/↓', description: 'Move down in list' },
    { key: 'k/↑', description: 'Move up in list' },
    { key: 'h/←', description: 'Move left / previous tab' },
    { key: 'l/→', description: 'Move right / next tab' },
    { key: 'g g', description: 'Go to first item' },
    { key: 'G', description: 'Go to last item' },
  ],
  actions: [
    { key: 'Enter', description: 'Select / open details' },
    { key: 'y', description: 'Confirm proposal' },
    { key: 'n', description: 'Reject proposal' },
    { key: 'Esc', description: 'Close modal / cancel' },
    { key: 'q', description: 'Close modal / quit view' },
    { key: 'Ctrl+B', description: 'Toggle sidebar' },
  ],
  modes: [
    { key: '?', description: 'Show help overlay' },
    { key: '/', description: 'Search mode' },
    { key: ':', description: 'Command mode' },
  ],
} as const;

// Command definitions for command mode (consolidated 4-tab layout)
export const COMMANDS = {
  quit: { aliases: ['q', 'quit'], description: 'Close current view' },
  search: { aliases: ['s', 'search'], description: 'Open search' },
  help: { aliases: ['h', 'help'], description: 'Show help' },
  refresh: { aliases: ['r', 'refresh'], description: 'Refresh data' },
  clear: { aliases: ['clear', 'cls'], description: 'Clear logs/history' },
  chat: { aliases: ['c', 'chat'], description: 'Focus chat input' },
  command: { aliases: ['cmd', 'command', 'home'], description: 'Go to command center' },
  intel: { aliases: ['intel', 'int'], description: 'Go to intel' },
  system: { aliases: ['sys', 'system'], description: 'Go to system' },
  config: { aliases: ['conf', 'config'], description: 'Go to config' },
} as const;

export type KeyboardMode = 'normal' | 'command' | 'search' | 'help' | 'input';

export interface KeyboardNavState {
  mode: KeyboardMode;
  commandBuffer: string;
  searchQuery: string;
  selectedIndex: number;
  maxIndex: number;
  isHelpOpen: boolean;
  lastKey: string;
  keySequence: string[];
}

export interface KeyboardNavHandlers {
  onNavigate?: (path: string) => void;
  onSelect?: (index: number) => void;
  onConfirm?: () => void;
  onReject?: () => void;
  onSearch?: (query: string) => void;
  onCommand?: (command: string) => void;
  onRefresh?: () => void;
  onClear?: () => void;
  onEscape?: () => void;
  onFocusChat?: () => void;
  onToggleSidebar?: () => void;
}

export interface UseKeyboardNavOptions {
  enabled?: boolean;
  maxIndex?: number;
  handlers?: KeyboardNavHandlers;
  captureInput?: boolean;
}

export interface UseKeyboardNavReturn {
  state: KeyboardNavState;
  setMode: (mode: KeyboardMode) => void;
  setSelectedIndex: (index: number) => void;
  setMaxIndex: (max: number) => void;
  moveUp: () => void;
  moveDown: () => void;
  moveToFirst: () => void;
  moveToLast: () => void;
  openHelp: () => void;
  closeHelp: () => void;
  toggleHelp: () => void;
  executeCommand: (command: string) => void;
  clearCommandBuffer: () => void;
}

export function useKeyboardNav(options: UseKeyboardNavOptions = {}): UseKeyboardNavReturn {
  const {
    enabled = true,
    maxIndex: initialMaxIndex = 0,
    handlers = {},
    captureInput = false,
  } = options;

  const router = useRouter();
  const keySequenceTimeout = useRef<NodeJS.Timeout | null>(null);
  // Use refs for transient state that shouldn't trigger re-registration of event listeners
  const keySequenceRef = useRef<string[]>([]);
  const lastKeyRef = useRef<string>('');

  const [state, setState] = useState<KeyboardNavState>({
    mode: 'normal',
    commandBuffer: '',
    searchQuery: '',
    selectedIndex: 0,
    maxIndex: initialMaxIndex,
    isHelpOpen: false,
    lastKey: '',
    keySequence: [],
  });

  // Update maxIndex when prop changes
  useEffect(() => {
    setState(prev => ({ ...prev, maxIndex: initialMaxIndex }));
  }, [initialMaxIndex]);

  // Navigation helpers
  const moveUp = useCallback(() => {
    setState(prev => ({
      ...prev,
      selectedIndex: Math.max(0, prev.selectedIndex - 1),
    }));
  }, []);

  const moveDown = useCallback(() => {
    setState(prev => ({
      ...prev,
      selectedIndex: Math.min(prev.maxIndex - 1, prev.selectedIndex + 1),
    }));
  }, []);

  const moveToFirst = useCallback(() => {
    setState(prev => ({ ...prev, selectedIndex: 0 }));
  }, []);

  const moveToLast = useCallback(() => {
    setState(prev => ({ ...prev, selectedIndex: Math.max(0, prev.maxIndex - 1) }));
  }, []);

  const setMode = useCallback((mode: KeyboardMode) => {
    setState(prev => ({
      ...prev,
      mode,
      commandBuffer: mode === 'command' ? '' : prev.commandBuffer,
      searchQuery: mode === 'search' ? '' : prev.searchQuery,
    }));
  }, []);

  const setSelectedIndex = useCallback((index: number) => {
    setState(prev => ({
      ...prev,
      selectedIndex: Math.max(0, Math.min(prev.maxIndex - 1, index)),
    }));
  }, []);

  const setMaxIndex = useCallback((max: number) => {
    setState(prev => ({ ...prev, maxIndex: max }));
  }, []);

  const openHelp = useCallback(() => {
    setState(prev => ({ ...prev, isHelpOpen: true, mode: 'help' }));
  }, []);

  const closeHelp = useCallback(() => {
    setState(prev => ({ ...prev, isHelpOpen: false, mode: 'normal' }));
  }, []);

  const toggleHelp = useCallback(() => {
    setState(prev => ({
      ...prev,
      isHelpOpen: !prev.isHelpOpen,
      mode: prev.isHelpOpen ? 'normal' : 'help',
    }));
  }, []);

  const clearCommandBuffer = useCallback(() => {
    setState(prev => ({ ...prev, commandBuffer: '', mode: 'normal' }));
  }, []);

  // Execute command from command mode
  const executeCommand = useCallback((command: string) => {
    const trimmedCommand = command.trim().toLowerCase();
    const parts = trimmedCommand.split(/\s+/);
    const cmd = parts[0];
    const args = parts.slice(1);

    // Find matching command
    for (const [key, cmdDef] of Object.entries(COMMANDS)) {
      if ((cmdDef.aliases as readonly string[]).includes(cmd)) {
        switch (key) {
          case 'quit':
            handlers.onEscape?.();
            break;
          case 'search':
            setMode('search');
            return;
          case 'help':
            openHelp();
            return;
          case 'refresh':
            handlers.onRefresh?.();
            break;
          case 'clear':
            handlers.onClear?.();
            break;
          case 'chat':
            handlers.onFocusChat?.();
            break;
          case 'command':
            router.push('/');
            break;
          case 'intel':
            router.push('/intel');
            break;
          case 'system':
            router.push('/system');
            break;
          case 'config':
            router.push('/config');
            break;
        }
        break;
      }
    }

    handlers.onCommand?.(command);
    clearCommandBuffer();
  }, [handlers, router, setMode, openHelp, clearCommandBuffer]);

  // Main keyboard event handler
  useEffect(() => {
    if (!enabled) return;

    const handleKeyDown = (event: KeyboardEvent) => {
      // Skip if user is typing in an input field (unless we're capturing input)
      const target = event.target as HTMLElement;
      const isInputField = target.tagName === 'INPUT' ||
                          target.tagName === 'TEXTAREA' ||
                          target.isContentEditable;

      if (isInputField && !captureInput && state.mode === 'normal') {
        return;
      }

      const key = event.key;

      // Update key sequence for multi-key commands (like 'gg') using refs
      // to avoid triggering re-renders and effect re-runs
      const newSequence = [...keySequenceRef.current, key];
      keySequenceRef.current = newSequence;
      lastKeyRef.current = key;

      // Clear key sequence after a delay
      if (keySequenceTimeout.current) {
        clearTimeout(keySequenceTimeout.current);
      }
      keySequenceTimeout.current = setTimeout(() => {
        keySequenceRef.current = [];
      }, 500);

      // Handle different modes
      switch (state.mode) {
        case 'help':
          if (key === 'Escape' || key === '?' || key === 'q') {
            event.preventDefault();
            closeHelp();
          }
          return;

        case 'command':
          event.preventDefault();
          if (key === 'Escape') {
            clearCommandBuffer();
          } else if (key === 'Enter') {
            executeCommand(state.commandBuffer);
          } else if (key === 'Backspace') {
            setState(prev => ({
              ...prev,
              commandBuffer: prev.commandBuffer.slice(0, -1),
            }));
            if (state.commandBuffer.length <= 1) {
              clearCommandBuffer();
            }
          } else if (key.length === 1) {
            setState(prev => ({
              ...prev,
              commandBuffer: prev.commandBuffer + key,
            }));
          }
          return;

        case 'search':
          if (key === 'Escape') {
            event.preventDefault();
            setMode('normal');
          } else if (key === 'Enter') {
            event.preventDefault();
            handlers.onSearch?.(state.searchQuery);
            setMode('normal');
          } else if (key === 'Backspace') {
            setState(prev => ({
              ...prev,
              searchQuery: prev.searchQuery.slice(0, -1),
            }));
          } else if (key.length === 1) {
            setState(prev => ({
              ...prev,
              searchQuery: prev.searchQuery + key,
            }));
          }
          return;

        case 'input':
          // Let normal input handling occur
          return;

        case 'normal':
        default:
          break;
      }

      // Normal mode key handling
      switch (key) {
        // Number key navigation (1-4)
        case '1':
        case '2':
        case '3':
        case '4': {
          event.preventDefault();
          const num = parseInt(key) as keyof typeof TAB_ROUTES;
          const route = TAB_ROUTES[num];
          if (route) {
            router.push(route.path);
            handlers.onNavigate?.(route.path);
          }
          break;
        }

        // Vim movement: down
        case 'j':
        case 'ArrowDown':
          event.preventDefault();
          moveDown();
          break;

        // Vim movement: up
        case 'k':
        case 'ArrowUp':
          event.preventDefault();
          moveUp();
          break;

        // Vim movement: left / previous tab
        case 'h':
        case 'ArrowLeft':
          event.preventDefault();
          // Navigate to previous tab
          const currentPath = window.location.pathname;
          const routes = Object.values(TAB_ROUTES);
          const currentIndex = routes.findIndex(r => r.path === currentPath);
          if (currentIndex > 0) {
            router.push(routes[currentIndex - 1].path);
          }
          break;

        // Vim movement: right / next tab
        case 'l':
        case 'ArrowRight':
          event.preventDefault();
          // Navigate to next tab
          const currPath = window.location.pathname;
          const allRoutes = Object.values(TAB_ROUTES);
          const currIndex = allRoutes.findIndex(r => r.path === currPath);
          if (currIndex < allRoutes.length - 1) {
            router.push(allRoutes[currIndex + 1].path);
          }
          break;

        // Go to first item (gg)
        case 'g':
          if (newSequence.length >= 2 && newSequence[newSequence.length - 2] === 'g') {
            event.preventDefault();
            moveToFirst();
          }
          break;

        // Go to last item (G)
        case 'G':
          if (!event.shiftKey) break;
          event.preventDefault();
          moveToLast();
          break;

        // Select / Enter
        case 'Enter':
          event.preventDefault();
          handlers.onSelect?.(state.selectedIndex);
          break;

        // Confirm (y)
        case 'y':
          event.preventDefault();
          handlers.onConfirm?.();
          break;

        // Reject (n)
        case 'n':
          event.preventDefault();
          handlers.onReject?.();
          break;

        // Help overlay (?)
        case '?':
          event.preventDefault();
          toggleHelp();
          break;

        // Search mode (/)
        case '/':
          event.preventDefault();
          setMode('search');
          break;

        // Command mode (:)
        case ':':
          event.preventDefault();
          setMode('command');
          break;

        // Escape / Close
        case 'Escape':
          event.preventDefault();
          handlers.onEscape?.();
          break;

        // Quit (q)
        case 'q':
          event.preventDefault();
          handlers.onEscape?.();
          break;

        // Sidebar toggle (Ctrl+B)
        case 'b':
          if (event.ctrlKey || event.metaKey) {
            event.preventDefault();
            handlers.onToggleSidebar?.();
          }
          break;
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => {
      window.removeEventListener('keydown', handleKeyDown);
      if (keySequenceTimeout.current) {
        clearTimeout(keySequenceTimeout.current);
      }
    };
  }, [
    enabled,
    // Only include specific state values that affect handler behavior
    // Excludes lastKey and keySequence which now use refs
    state.mode,
    state.commandBuffer,
    state.searchQuery,
    state.selectedIndex,
    captureInput,
    router,
    handlers,
    moveUp,
    moveDown,
    moveToFirst,
    moveToLast,
    setMode,
    toggleHelp,
    closeHelp,
    executeCommand,
    clearCommandBuffer,
  ]);

  return {
    state,
    setMode,
    setSelectedIndex,
    setMaxIndex,
    moveUp,
    moveDown,
    moveToFirst,
    moveToLast,
    openHelp,
    closeHelp,
    toggleHelp,
    executeCommand,
    clearCommandBuffer,
  };
}

export default useKeyboardNav;
