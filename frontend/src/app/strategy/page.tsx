'use client';

// Force dynamic rendering to prevent SSG issues with client-side stores
export const dynamic = 'force-dynamic';

import { useEffect } from 'react';
import { useRouter } from 'next/navigation';

/**
 * Strategy page - Redirects to INTEL
 * Strategy management is now consolidated in the INTEL page
 */
export default function StrategyPage() {
  const router = useRouter();

  useEffect(() => {
    router.replace('/intel');
  }, [router]);

  return null;
}
