/**
 * useListKeyboardNav - Keyboard navigation for list/table components
 *
 * Provides vim-style (j/k) and arrow key navigation for lists.
 * Integrates with the main keyboard navigation system.
 */

import { useEffect, useCallback, useState, useRef } from 'react';
import { useKeyboardNavContext } from './KeyboardNavProvider';

interface UseListKeyboardNavOptions {
  items: unknown[];
  onSelect?: (index: number, item: unknown) => void;
  enabled?: boolean;
  wrapAround?: boolean;
  pageSize?: number;
}

interface UseListKeyboardNavReturn {
  selectedIndex: number;
  setSelectedIndex: (index: number) => void;
  moveUp: () => void;
  moveDown: () => void;
  moveToFirst: () => void;
  moveToLast: () => void;
  pageUp: () => void;
  pageDown: () => void;
  selectCurrent: () => void;
  isSelected: (index: number) => boolean;
}

export function useListKeyboardNav({
  items,
  onSelect,
  enabled = true,
  wrapAround = false,
  pageSize = 10,
}: UseListKeyboardNavOptions): UseListKeyboardNavReturn {
  const [selectedIndex, setSelectedIndex] = useState(0);
  const keyboardNav = useKeyboardNavContext();
  const itemsRef = useRef(items);

  // Keep items ref updated
  useEffect(() => {
    itemsRef.current = items;
  }, [items]);

  // Reset selection if items change significantly
  useEffect(() => {
    if (selectedIndex >= items.length) {
      setSelectedIndex(Math.max(0, items.length - 1));
    }
  }, [items.length, selectedIndex]);

  // Update the parent keyboard nav max index
  useEffect(() => {
    if (enabled) {
      keyboardNav.setMaxIndex(items.length);
    }
  }, [items.length, enabled, keyboardNav]);

  // Sync with parent keyboard nav selected index
  useEffect(() => {
    if (enabled && keyboardNav.state.selectedIndex !== selectedIndex) {
      setSelectedIndex(keyboardNav.state.selectedIndex);
    }
  }, [enabled, keyboardNav.state.selectedIndex, selectedIndex]);

  const moveUp = useCallback(() => {
    setSelectedIndex((prev) => {
      const maxIndex = itemsRef.current.length - 1;
      if (prev <= 0) {
        return wrapAround ? maxIndex : 0;
      }
      return prev - 1;
    });
  }, [wrapAround]);

  const moveDown = useCallback(() => {
    setSelectedIndex((prev) => {
      const maxIndex = itemsRef.current.length - 1;
      if (prev >= maxIndex) {
        return wrapAround ? 0 : maxIndex;
      }
      return prev + 1;
    });
  }, [wrapAround]);

  const moveToFirst = useCallback(() => {
    setSelectedIndex(0);
  }, []);

  const moveToLast = useCallback(() => {
    setSelectedIndex(Math.max(0, itemsRef.current.length - 1));
  }, []);

  const pageUp = useCallback(() => {
    setSelectedIndex((prev) => Math.max(0, prev - pageSize));
  }, [pageSize]);

  const pageDown = useCallback(() => {
    setSelectedIndex((prev) =>
      Math.min(itemsRef.current.length - 1, prev + pageSize)
    );
  }, [pageSize]);

  const selectCurrent = useCallback(() => {
    if (itemsRef.current[selectedIndex]) {
      onSelect?.(selectedIndex, itemsRef.current[selectedIndex]);
    }
  }, [selectedIndex, onSelect]);

  const isSelected = useCallback((index: number) => {
    return index === selectedIndex;
  }, [selectedIndex]);

  // Register handlers with parent keyboard nav
  useEffect(() => {
    if (!enabled) return;

    keyboardNav.registerHandlers({
      onSelect: (index) => {
        if (itemsRef.current[index]) {
          onSelect?.(index, itemsRef.current[index]);
        }
      },
    });

    return () => {
      keyboardNav.unregisterHandlers();
    };
  }, [enabled, keyboardNav, onSelect]);

  return {
    selectedIndex,
    setSelectedIndex,
    moveUp,
    moveDown,
    moveToFirst,
    moveToLast,
    pageUp,
    pageDown,
    selectCurrent,
    isSelected,
  };
}

export default useListKeyboardNav;
