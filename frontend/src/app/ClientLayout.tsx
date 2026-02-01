'use client';

import '@fontsource/fira-code/400.css';
import '@fontsource/fira-code/500.css';
import '@fontsource/fira-code/600.css';
import '@fontsource/jetbrains-mono/400.css';
import '@fontsource/jetbrains-mono/500.css';
import '@/styles/globals.css';
import { KeyboardNavProvider } from '@/hooks/KeyboardNavProvider';
import { HelpOverlay } from '@/components/shared/HelpOverlay';
import { CommandLine } from '@/components/shared/CommandLine';
import { TerminalFrame } from '@/components/layout/TerminalFrame';

/**
 * ClientLayout - Client-side layout wrapper
 *
 * Provides:
 * - Font loading (Fira Code, JetBrains Mono)
 * - Global styles
 * - Keyboard navigation context
 * - Terminal frame with Header, Navigation, StatusBar
 * - Help overlay and command line overlays
 */
export function ClientLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <KeyboardNavProvider>
      <TerminalFrame>
        {children}
      </TerminalFrame>
      <HelpOverlay />
      <CommandLine />
    </KeyboardNavProvider>
  );
}
