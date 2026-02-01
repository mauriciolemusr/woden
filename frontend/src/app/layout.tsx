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
 * RootLayout - Main application layout with terminal frame
 *
 * Provides:
 * - Font loading (Fira Code, JetBrains Mono)
 * - Global styles
 * - Keyboard navigation context
 * - Terminal frame with Header, Navigation, StatusBar
 * - Help overlay and command line overlays
 */
export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" className="dark">
      <head>
        <title>WODEN Trading Terminal</title>
        <meta name="description" content="AI-powered trading assistant terminal" />
        <meta name="viewport" content="width=device-width, initial-scale=1" />
        <meta name="theme-color" content="#0a0a0a" />
      </head>
      <body className="bg-terminal-bg text-terminal-text font-mono antialiased overflow-hidden">
        <KeyboardNavProvider>
          <TerminalFrame>
            {children}
          </TerminalFrame>
          <HelpOverlay />
          <CommandLine />
        </KeyboardNavProvider>
      </body>
    </html>
  );
}
