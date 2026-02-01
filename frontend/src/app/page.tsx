'use client';

// Force dynamic rendering to prevent SSG issues with client-side stores
export const dynamic = 'force-dynamic';

import { useEffect } from 'react';
import { useRouter } from 'next/navigation';

/**
 * Root page - Redirects to COMMAND page
 * The root route now redirects to /command which is the main command center
 */
export default function RootPage() {
  const router = useRouter();

  useEffect(() => {
    router.replace('/command');
  }, [router]);

  // Return empty div while redirecting
  return (
    <div className="redirect-container">
      <style jsx>{`
        .redirect-container {
          flex: 1;
          display: flex;
          align-items: center;
          justify-content: center;
          font-family: var(--font-mono, 'Fira Code', monospace);
          color: var(--text-dim, #666666);
        }
      `}</style>
    </div>
  );
}
