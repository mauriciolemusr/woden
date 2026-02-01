'use client';

/**
 * NotFound - 404 page for the app router
 */
export default function NotFound() {
  return (
    <div className="flex flex-col items-center justify-center h-full p-8">
      <div className="text-terminal-amber text-6xl font-bold mb-4">404</div>
      <div className="text-terminal-text text-lg mb-2">PAGE NOT FOUND</div>
      <div className="text-terminal-dim text-sm">
        The requested page does not exist.
      </div>
      <a
        href="/"
        className="mt-6 px-4 py-2 border border-terminal-green text-terminal-green hover:bg-terminal-green hover:text-terminal-bg transition-colors"
      >
        Return to Dashboard
      </a>
    </div>
  );
}
