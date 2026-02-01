'use client';

// Force dynamic rendering to prevent SSG issues with client-side stores
export const dynamic = 'force-dynamic';

import { useEffect } from 'react';
import { useRouter } from 'next/navigation';

/**
 * Logs page - Redirects to SYSTEM
 * Logs are now consolidated in the SYSTEM page
 */
export default function LogsPage() {
  const router = useRouter();

  useEffect(() => {
    router.replace('/system');
  }, [router]);

  return null;
}
