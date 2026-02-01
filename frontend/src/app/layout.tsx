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
      </head>
      <body className="bg-terminal-bg text-terminal-text font-mono antialiased min-h-screen">
        <KeyboardNavProvider>
          {children}
          <HelpOverlay />
          <CommandLine />
        </KeyboardNavProvider>
      </body>
    </html>
  );
}
