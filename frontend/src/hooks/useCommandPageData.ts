'use client';

import { useMemo } from 'react';
import { usePortfolioStore } from '@/stores/portfolioStore';
import { usePositionStore } from '@/stores/positionStore';
import { useProposalStore } from '@/stores/proposalStore';
import { useSystemStore } from '@/stores/systemStore';
import type { Position, Proposal, Portfolio, TradingMode } from '@/types/trading';

export interface CommandPageData {
  // Portfolio data
  portfolio: {
    totalValue: number;
    cash: number;
    dayPnL: number;
    dayPnLPercent: number;
    openPnL: number;
  };

  // Positions
  positions: Position[];
  positionCount: number;
  totalPositionValue: number;

  // Proposals
  proposals: Proposal[];
  activeProposals: Proposal[];
  selectedProposalId: string | null;
  activeProposalCount: number;

  // System status
  systemStatus: {
    brokerConnected: boolean;
    claudeConnected: boolean;
    wsConnected: boolean;
    messagingConnected: boolean;
    tradingMode: TradingMode;
  };

  // Computed values
  isAllConnected: boolean;
  hasActiveProposals: boolean;
  hasOpenPositions: boolean;
}

/**
 * useCommandPageData - Composite hook for COMMAND page
 * Aggregates portfolio, positions, proposals, and system status data
 */
export function useCommandPageData(): CommandPageData {
  // Portfolio store
  const totalValue = usePortfolioStore((state) => state.totalValue);
  const cash = usePortfolioStore((state) => state.cash);
  const dayPnL = usePortfolioStore((state) => state.dayPnL);
  const dayPnLPercent = usePortfolioStore((state) => state.dayPnLPercent);
  const openPnL = usePortfolioStore((state) => state.openPnL);

  // Position store
  const getPositionsArray = usePositionStore((state) => state.getPositionsArray);

  // Proposal store
  const getProposalsArray = useProposalStore((state) => state.getProposalsArray);
  const getActiveProposals = useProposalStore((state) => state.getActiveProposals);
  const selectedProposalId = useProposalStore((state) => state.selectedProposalId);

  // System store
  const brokerConnected = useSystemStore((state) => state.brokerConnected);
  const claudeConnected = useSystemStore((state) => state.claudeConnected);
  const wsConnected = useSystemStore((state) => state.wsConnected);
  const messagingConnected = useSystemStore((state) => state.messagingConnected);
  const tradingMode = useSystemStore((state) => state.tradingMode);

  // Memoized computations
  const positions = useMemo(() => getPositionsArray(), [getPositionsArray]);
  const proposals = useMemo(() => getProposalsArray(), [getProposalsArray]);
  const activeProposals = useMemo(() => getActiveProposals(), [getActiveProposals]);

  const totalPositionValue = useMemo(() => {
    return positions.reduce((total, pos) => total + (pos.currentPrice * pos.quantity), 0);
  }, [positions]);

  const isAllConnected = brokerConnected && claudeConnected && wsConnected;

  return {
    portfolio: {
      totalValue,
      cash,
      dayPnL,
      dayPnLPercent,
      openPnL,
    },
    positions,
    positionCount: positions.length,
    totalPositionValue,
    proposals,
    activeProposals,
    selectedProposalId,
    activeProposalCount: activeProposals.length,
    systemStatus: {
      brokerConnected,
      claudeConnected,
      wsConnected,
      messagingConnected,
      tradingMode,
    },
    isAllConnected,
    hasActiveProposals: activeProposals.length > 0,
    hasOpenPositions: positions.length > 0,
  };
}

export default useCommandPageData;
