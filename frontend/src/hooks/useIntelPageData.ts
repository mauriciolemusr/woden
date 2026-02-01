'use client';

import { useMemo } from 'react';
import { usePortfolioStore } from '@/stores/portfolioStore';
import { useStrategyStore, Strategy, Rule, EvolutionEvent, Persona } from '@/stores/strategyStore';
import type { Trade, PnLDataPoint } from '@/types/trading';

export interface TradeStats {
  totalTrades: number;
  winCount: number;
  lossCount: number;
  winRate: number;
  totalPnL: number;
  avgWin: number;
  avgLoss: number;
  profitFactor: number;
  bestTrade: number;
  worstTrade: number;
}

export interface IntelPageData {
  // Trade history
  recentTrades: Trade[];
  pnlHistory: PnLDataPoint[];
  tradeStats: TradeStats;

  // Strategy data
  strategies: Strategy[];
  rules: Rule[];
  selectedRuleId: string | null;
  activeRules: Rule[];

  // Evolution data
  evolutionHistory: EvolutionEvent[];
  recentEvolutions: EvolutionEvent[];

  // Persona
  persona: Persona | null;

  // Computed values
  hasTradeHistory: boolean;
  hasStrategies: boolean;
  hasEvolutionHistory: boolean;
}

/**
 * useIntelPageData - Composite hook for INTEL page
 * Aggregates trade history, strategy performance, and evolution data
 */
export function useIntelPageData(): IntelPageData {
  // Portfolio store (for trade history)
  const recentTrades = usePortfolioStore((state) => state.recentTrades);
  const pnlHistory = usePortfolioStore((state) => state.pnlHistory);

  // Strategy store
  const strategies = useStrategyStore((state) => state.strategies);
  const rules = useStrategyStore((state) => state.rules);
  const selectedRuleId = useStrategyStore((state) => state.selectedRuleId);
  const evolutionHistory = useStrategyStore((state) => state.evolutionHistory);
  const persona = useStrategyStore((state) => state.persona);

  // Computed: active rules
  const activeRules = useMemo(() => {
    return rules.filter((rule) => rule.active);
  }, [rules]);

  // Computed: recent evolution events (last 5)
  const recentEvolutions = useMemo(() => {
    return evolutionHistory.slice(0, 5);
  }, [evolutionHistory]);

  // Computed: trade statistics
  const tradeStats = useMemo((): TradeStats => {
    if (recentTrades.length === 0) {
      return {
        totalTrades: 0,
        winCount: 0,
        lossCount: 0,
        winRate: 0,
        totalPnL: 0,
        avgWin: 0,
        avgLoss: 0,
        profitFactor: 0,
        bestTrade: 0,
        worstTrade: 0,
      };
    }

    const wins = recentTrades.filter((t) => t.pnl > 0);
    const losses = recentTrades.filter((t) => t.pnl < 0);

    const totalWinAmount = wins.reduce((sum, t) => sum + t.pnl, 0);
    const totalLossAmount = Math.abs(losses.reduce((sum, t) => sum + t.pnl, 0));

    const pnls = recentTrades.map((t) => t.pnl);

    return {
      totalTrades: recentTrades.length,
      winCount: wins.length,
      lossCount: losses.length,
      winRate: recentTrades.length > 0 ? (wins.length / recentTrades.length) * 100 : 0,
      totalPnL: recentTrades.reduce((sum, t) => sum + t.pnl, 0),
      avgWin: wins.length > 0 ? totalWinAmount / wins.length : 0,
      avgLoss: losses.length > 0 ? totalLossAmount / losses.length : 0,
      profitFactor: totalLossAmount > 0 ? totalWinAmount / totalLossAmount : totalWinAmount > 0 ? Infinity : 0,
      bestTrade: pnls.length > 0 ? Math.max(...pnls) : 0,
      worstTrade: pnls.length > 0 ? Math.min(...pnls) : 0,
    };
  }, [recentTrades]);

  return {
    recentTrades,
    pnlHistory,
    tradeStats,
    strategies,
    rules,
    selectedRuleId,
    activeRules,
    evolutionHistory,
    recentEvolutions,
    persona,
    hasTradeHistory: recentTrades.length > 0,
    hasStrategies: strategies.length > 0,
    hasEvolutionHistory: evolutionHistory.length > 0,
  };
}

export default useIntelPageData;
