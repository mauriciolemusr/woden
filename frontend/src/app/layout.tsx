import type { Metadata } from 'next';
import { ClientLayout } from './ClientLayout';

// Force dynamic rendering for all pages to prevent SSG issues with client-side stores
export const dynamic = 'force-dynamic';

export const metadata: Metadata = {
  title: 'WODEN Trading Terminal',
  description: 'AI-powered trading assistant terminal',
};

/**
 * RootLayout - Server-side layout component
 *
 * Wraps all pages with the ClientLayout which provides:
 * - Keyboard navigation context
 * - Terminal frame (Header, Navigation, StatusBar)
 * - Help overlay and command line overlays
 */
export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" className="dark">
      <body className="bg-terminal-bg text-terminal-text font-mono antialiased overflow-hidden">
        <ClientLayout>
          {children}
        </ClientLayout>
      </body>
    </html>
  );
}
