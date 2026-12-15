'use client';

import { useCallback, useEffect, useState } from 'react';

const API_BASE = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8765';
const POLL_INTERVAL = 30_000;

export interface PortfolioSummary {
  position_count: number;
  total_market_value: string;
  total_unrealized_pnl: string;
  total_realized_pnl: string;
  total_pnl: string;
}

export interface OpenPosition {
  id: string;
  symbol: string;
  side: string;
  quantity: number;
  entry_price: string;
  current_price: string | null;
  unrealized_pnl: string;
  unrealized_pnl_percent: string;
  stop_price: string | null;
}

export interface UsePositionsReturn {
  summary: PortfolioSummary | null;
  positions: OpenPosition[];
  loading: boolean;
  error: string | null;
  refresh: () => Promise<void>;
}

export function usePositions(): UsePositionsReturn {
  const [summary, setSummary] = useState<PortfolioSummary | null>(null);
  const [positions, setPositions] = useState<OpenPosition[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [summaryRes, openRes] = await Promise.all([
        fetch(`${API_BASE}/api/positions/summary`),
        fetch(`${API_BASE}/api/positions/open`),
      ]);
      if (!summaryRes.ok) throw new Error(`Summary: HTTP ${summaryRes.status}`);
      if (!openRes.ok) throw new Error(`Open: HTTP ${openRes.status}`);
      const summaryData = await summaryRes.json();
      const openData = await openRes.json();
      setSummary(summaryData);
      setPositions(openData.positions ?? []);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to load positions');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    refresh();
    const id = setInterval(refresh, POLL_INTERVAL);
    return () => clearInterval(id);
  }, [refresh]);

  return { summary, positions, loading, error, refresh };
}

export default usePositions;
