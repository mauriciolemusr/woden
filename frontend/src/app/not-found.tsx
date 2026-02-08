// Force dynamic rendering to avoid SSR issues with client components
export const dynamic = 'force-dynamic';

export default function NotFound() {
  return (
    <main className="flex min-h-screen items-center justify-center">
      <div className="text-center space-y-4">
        <h1 className="text-4xl font-semibold text-woden-accent">404</h1>
        <p className="text-woden-muted">Page not found.</p>
      </div>
    </main>
  );
}
