'use client';

import { useCallback, useEffect, useState } from 'react';

const API_BASE = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8765';
const POLL_INTERVAL = 60_000;

export interface WatchlistQuote {
  symbol: string;
  last_price: number;
  change: number | null;
  change_percent: number | null;
}

export interface UseWatchlistDataReturn {
  quotes: WatchlistQuote[];
  watchlistName: string | null;
  loading: boolean;
  error: string | null;
  refresh: () => Promise<void>;
}

export function useWatchlistData(): UseWatchlistDataReturn {
  const [quotes, setQuotes] = useState<WatchlistQuote[]>([]);
  const [watchlistName, setWatchlistName] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      // Get all watchlists and find the default one
      const wlRes = await fetch(`${API_BASE}/api/market/watchlists`);
      if (!wlRes.ok) throw new Error(`Watchlists: HTTP ${wlRes.status}`);
      const watchlists = await wlRes.json();

      const defaultWl = watchlists.find((wl: { is_default: boolean }) => wl.is_default) ?? watchlists[0];
      if (!defaultWl) {
        setQuotes([]);
        setWatchlistName(null);
        return;
      }

      setWatchlistName(defaultWl.name);

      if (!defaultWl.symbols || defaultWl.symbols.length === 0) {
        setQuotes([]);
        return;
      }

      // Get quotes for the watchlist
      const quotesRes = await fetch(`${API_BASE}/api/market/watchlists/${defaultWl.id}/quotes`);
      if (!quotesRes.ok) throw new Error(`Quotes: HTTP ${quotesRes.status}`);
      const quotesData = await quotesRes.json();

      const quoteList: WatchlistQuote[] = Object.values(quotesData.quotes ?? {}).map((q: any) => ({
        symbol: q.symbol,
        last_price: Number(q.last_price),
        change: q.change != null ? Number(q.change) : null,
        change_percent: q.change_percent != null ? Number(q.change_percent) : null,
      }));

      // Sort by symbol
      quoteList.sort((a, b) => a.symbol.localeCompare(b.symbol));
      setQuotes(quoteList);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to load watchlist');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    refresh();
    const id = setInterval(refresh, POLL_INTERVAL);
    return () => clearInterval(id);
  }, [refresh]);

  return { quotes, watchlistName, loading, error, refresh };
}

export default useWatchlistData;
