import nextDynamic from 'next/dynamic';

// Skip static prerendering — this page requires client-side WebSocket
export const dynamic = 'force-dynamic';

const HomeClient = nextDynamic(() => import('@/components/layout/HomeClient'), {
  ssr: false,
});

export default function Home() {
  return <HomeClient />;
}
