'use client';

// Force dynamic rendering to prevent SSG issues with client-side stores
export const dynamic = 'force-dynamic';

import { useEffect } from 'react';
import { useRouter } from 'next/navigation';

/**
 * Positions page - Redirects to COMMAND
 * Positions are now consolidated in the COMMAND page
 */
export default function PositionsPage() {
  const router = useRouter();

  useEffect(() => {
    router.replace('/command');
  }, [router]);

  return null;
}
