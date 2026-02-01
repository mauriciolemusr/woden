'use client';

import { useEffect } from 'react';

/**
 * Error - Error boundary for the app router
 */
export default function Error({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    console.error('Application error:', error);
  }, [error]);

  return (
    <div className="flex flex-col items-center justify-center h-full p-8">
      <div className="text-terminal-red text-6xl font-bold mb-4">ERROR</div>
      <div className="text-terminal-text text-lg mb-2">SOMETHING WENT WRONG</div>
      <div className="text-terminal-dim text-sm mb-4 max-w-md text-center">
        {error.message || 'An unexpected error occurred.'}
      </div>
      <button
        onClick={reset}
        className="px-4 py-2 border border-terminal-amber text-terminal-amber hover:bg-terminal-amber hover:text-terminal-bg transition-colors"
      >
        Try Again
      </button>
    </div>
  );
}
