/**
 * Hooks barrel file - exports all custom hooks
 */

// Main keyboard navigation hook
export { useKeyboardNav, TAB_ROUTES, KEYBOARD_SHORTCUTS, COMMANDS } from './useKeyboardNav';
export type {
  KeyboardMode,
  KeyboardNavState,
  KeyboardNavHandlers,
  UseKeyboardNavOptions,
  UseKeyboardNavReturn,
} from './useKeyboardNav';

// Keyboard navigation provider
export { KeyboardNavProvider, useKeyboardNavContext } from './KeyboardNavProvider';

// List keyboard navigation
export { useListKeyboardNav } from './useListKeyboardNav';

// Proposal actions
export { useProposalActions } from './useProposalActions';

// Composite page data hooks
export { useCommandPageData } from './useCommandPageData';
export type { CommandPageData } from './useCommandPageData';

export { useIntelPageData } from './useIntelPageData';
export type { IntelPageData, TradeStats } from './useIntelPageData';

export { useSystemPageData } from './useSystemPageData';
export type { SystemPageData, LogStats, ConnectionStatus } from './useSystemPageData';
