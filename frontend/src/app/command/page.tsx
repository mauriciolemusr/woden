'use client';

// Force dynamic rendering to prevent SSG issues with client-side stores
export const dynamic = 'force-dynamic';

/**
 * COMMAND Page - Unified command center combining Dashboard, Positions, and Proposals
 *
 * Layout:
 * - Top row: PortfolioSummary | ActiveProposals | SystemStatus
 * - Middle row: PnLSparkline
 * - Bottom row: PositionsTable | ProposalDetail
 */

import { useState, useEffect, useCallback, useMemo, useRef } from 'react';
import { PortfolioSummary } from '@/components/dashboard/PortfolioSummary';
import { ActiveProposals } from '@/components/dashboard/ActiveProposals';
import { SystemStatus } from '@/components/dashboard/SystemStatus';
import { PnLSparkline } from '@/components/dashboard/PnLSparkline';
import { PositionsTable } from '@/components/positions/PositionsTable';
import { ProposalCard } from '@/components/proposals/ProposalCard';
import { ProposalDetail } from '@/components/proposals/ProposalDetail';
import { TerminalPanel } from '@/components/shared/TerminalPanel';
import { TerminalText } from '@/components/shared/TerminalText';
import { useWebSocket } from '@/hooks/useWebSocket';
import { usePortfolioStore } from '@/stores/portfolioStore';
import { useProposalStore } from '@/stores/proposalStore';
import { useSystemStore } from '@/stores/systemStore';
import { useKeyboardNavContext } from '@/hooks/KeyboardNavProvider';
import type { Position, Proposal } from '@/types/trading';
import type { WSMessage } from '@/types/websocket';

export default function CommandPage() {
  const [selectedPosition, setSelectedPosition] = useState<Position | null>(null);
  const [filter, setFilter] = useState<'all' | 'active' | 'expired'>('active');

  // Portfolio store
  const updatePortfolio = usePortfolioStore((state) => state.updatePortfolio);
  const updatePosition = usePortfolioStore((state) => state.updatePosition);
  const removePosition = usePortfolioStore((state) => state.removePosition);
  const addTrade = usePortfolioStore((state) => state.addTrade);

  // Proposal store
  const { proposals, selectedProposalId, selectProposal, addProposal, updateProposal, removeProposal, getProposalsArray } = useProposalStore();

  // System store
  const updateStatus = useSystemStore((state) => state.updateStatus);
  const addAlert = useSystemStore((state) => state.addAlert);

  // Keyboard navigation
  const { state, setMaxIndex, registerHandlers, unregisterHandlers } = useKeyboardNavContext();
  const lastSelectedIndexRef = useRef(state.selectedIndex);

  // Memoize proposals array
  const proposalsArray = useMemo(() => getProposalsArray(), [proposals]);

  // Filter proposals
  const filteredProposals = useMemo(() =>
    proposalsArray.filter((p) => {
      switch (filter) {
        case 'active':
          return p.status === 'PROPOSED' || p.status === 'PENDING_CONFIRMATION';
        case 'expired':
          return p.status === 'EXPIRED' || p.status === 'REJECTED';
        case 'all':
        default:
          return true;
      }
    }), [proposalsArray, filter]);

  const selectedProposal = proposals.get(selectedProposalId || '');
  const activeProposals = proposalsArray.filter(
    (p) => p.status === 'PROPOSED' || p.status === 'PENDING_CONFIRMATION'
  );

  const handleMessage = (message: WSMessage) => {
    switch (message.type) {
      case 'portfolio.update':
        updatePortfolio(message.data);
        break;
      case 'position.update':
        updatePosition({
          id: message.data.symbol,
          symbol: message.data.symbol,
          quantity: message.data.quantity,
          currentPrice: message.data.currentPrice,
          pnl: message.data.pnl,
          pnlPercent: message.data.pnlPercent,
          entryPrice: 0,
          marketValue: message.data.currentPrice * message.data.quantity,
          costBasis: 0,
          dayPnl: 0,
          dayPnlPercent: 0,
          stopLoss: null,
          takeProfit: null,
          strategy: '',
          openedAt: '',
        });
        break;
      case 'position.opened':
        updatePosition({
          id: message.data.symbol,
          symbol: message.data.symbol,
          quantity: message.data.quantity,
          entryPrice: message.data.entryPrice,
          currentPrice: message.data.entryPrice,
          marketValue: message.data.entryPrice * message.data.quantity,
          costBasis: message.data.entryPrice * message.data.quantity,
          pnl: 0,
          pnlPercent: 0,
          dayPnl: 0,
          dayPnlPercent: 0,
          stopLoss: message.data.stopLoss,
          takeProfit: null,
          strategy: message.data.strategy,
          openedAt: new Date().toISOString(),
        });
        break;
      case 'position.closed':
        removePosition(message.data.symbol);
        addAlert({
          id: `close-${message.data.symbol}-${Date.now()}`,
          type: 'SIGNAL',
          symbol: message.data.symbol,
          message: `Position closed at $${message.data.exitPrice.toFixed(2)} | P&L: ${message.data.pnl >= 0 ? '+' : ''}$${message.data.pnl.toFixed(2)}`,
          level: message.data.pnl >= 0 ? 'info' : 'warning',
          timestamp: new Date().toISOString(),
        });
        break;
      case 'trade.executed':
        addTrade({
          id: message.data.id,
          symbol: message.data.symbol,
          side: message.data.side,
          quantity: message.data.quantity,
          price: message.data.price,
          pnl: message.data.pnl,
          pnlPercent: 0,
          strategy: message.data.strategy,
          executedAt: message.data.timestamp,
        });
        break;
      case 'proposal.created':
        addProposal({
          id: message.data.id,
          symbol: message.data.symbol,
          side: message.data.side,
          orderType: 'LIMIT',
          quantity: message.data.quantity,
          limitPrice: message.data.price,
          stopPrice: null,
          confidence: message.data.confidence,
          reasoning: {
            thesis: message.data.reasoning,
            catalysts: [],
            risks: [],
          },
          stopLoss: 0,
          takeProfit: [],
          status: 'PROPOSED',
          createdAt: new Date().toISOString(),
          expiresAt: message.data.expiresAt,
          remainingSeconds: 600,
        });
        break;
      case 'proposal.confirmed':
        updateProposal(message.data.id, { status: 'CONFIRMED' });
        break;
      case 'proposal.rejected':
        updateProposal(message.data.id, { status: 'REJECTED' });
        break;
      case 'proposal.expiring':
        updateProposal(message.data.id, { remainingSeconds: message.data.remainingSeconds });
        break;
      case 'system.status':
        updateStatus({
          brokerConnected: message.data.brokerConnected,
          claudeConnected: message.data.claudeConnected,
          wsConnected: message.data.wsConnected,
          messagingConnected: message.data.whatsappConnected,
          tradingMode: message.data.tradingMode,
        });
        break;
      case 'system.alert':
        addAlert({
          id: `alert-${Date.now()}`,
          type: 'SYSTEM',
          message: message.data.message,
          level: message.data.level,
          timestamp: new Date().toISOString(),
        });
        break;
    }
  };

  const { isConnected, subscribe, send } = useWebSocket({
    onMessage: handleMessage,
    onConnect: () => {
      updateStatus({ wsConnected: true });
    },
    onDisconnect: () => {
      updateStatus({ wsConnected: false });
    },
  });

  useEffect(() => {
    if (isConnected) {
      subscribe(['portfolio', 'positions', 'proposals', 'trades', 'system']);
    }
  }, [isConnected, subscribe]);

  // Confirm proposal action
  const handleConfirm = useCallback((proposal?: Proposal) => {
    const target = proposal || selectedProposal;
    if (!target || !isConnected) return;

    send({
      type: 'confirm_proposal',
      proposalId: target.id,
    });

    updateProposal(target.id, { status: 'PENDING_CONFIRMATION' });
  }, [selectedProposal, isConnected, send, updateProposal]);

  // Reject proposal action
  const handleReject = useCallback((proposal?: Proposal) => {
    const target = proposal || selectedProposal;
    if (!target || !isConnected) return;

    send({
      type: 'reject_proposal',
      proposalId: target.id,
      reason: 'User rejected',
    });

    updateProposal(target.id, { status: 'REJECTED' });
  }, [selectedProposal, isConnected, send, updateProposal]);

  // Handle selection change from keyboard navigation
  const handleSelect = useCallback((index: number) => {
    if (filteredProposals[index]) {
      selectProposal(filteredProposals[index].id);
    }
  }, [filteredProposals, selectProposal]);

  // Register keyboard handlers
  useEffect(() => {
    setMaxIndex(filteredProposals.length);

    registerHandlers({
      onConfirm: () => handleConfirm(),
      onReject: () => handleReject(),
      onSelect: (index) => {
        if (typeof index === 'number') {
          handleSelect(index);
        }
      },
    });

    return () => unregisterHandlers();
  }, [
    filteredProposals.length,
    setMaxIndex,
    registerHandlers,
    unregisterHandlers,
    handleConfirm,
    handleReject,
    handleSelect,
  ]);

  // Update selection when navigating
  useEffect(() => {
    if (state.selectedIndex !== lastSelectedIndexRef.current) {
      lastSelectedIndexRef.current = state.selectedIndex;
      if (filteredProposals[state.selectedIndex]) {
        selectProposal(filteredProposals[state.selectedIndex].id);
      }
    }
  }, [state.selectedIndex, filteredProposals, selectProposal]);

  return (
    <div className="command-page">
      {/* Top row: Portfolio, Proposals, System Status */}
      <div className="command-row top-row">
        <div className="command-col">
          <PortfolioSummary />
        </div>
        <div className="command-col">
          <ActiveProposals />
        </div>
        <div className="command-col">
          <SystemStatus />
        </div>
      </div>

      {/* Middle row: P&L Sparkline */}
      <div className="command-row sparkline-row">
        <PnLSparkline />
      </div>

      {/* Bottom row: Positions and Proposals */}
      <div className="command-row bottom-row">
        {/* Positions Table */}
        <div className="positions-section">
          <PositionsTable onSelectPosition={setSelectedPosition} />
        </div>

        {/* Proposals Panel */}
        <div className="proposals-section">
          <TerminalPanel
            title={`PROPOSALS (${activeProposals.length} active)`}
            headerActions={
              <div className="filter-buttons">
                <button
                  className={`filter-btn ${filter === 'active' ? 'active' : ''}`}
                  onClick={() => setFilter('active')}
                >
                  Active
                </button>
                <button
                  className={`filter-btn ${filter === 'all' ? 'active' : ''}`}
                  onClick={() => setFilter('all')}
                >
                  All
                </button>
              </div>
            }
          >
            <div className="proposals-list">
              {filteredProposals.length === 0 ? (
                <div className="empty-state">
                  <TerminalText dim>No proposals</TerminalText>
                </div>
              ) : (
                filteredProposals.slice(0, 5).map((proposal) => (
                  <ProposalCard
                    key={proposal.id}
                    proposal={proposal}
                    isSelected={selectedProposalId === proposal.id}
                    onSelect={(p) => selectProposal(p.id)}
                    onConfirm={() => handleConfirm(proposal)}
                    onReject={() => handleReject(proposal)}
                  />
                ))
              )}
            </div>
          </TerminalPanel>
        </div>
      </div>

      {/* Keyboard hints */}
      <div className="keyboard-bar">
        <span className="key-hint">
          <kbd>j</kbd>/<kbd>k</kbd> Navigate
        </span>
        <span className="key-hint">
          <kbd>y</kbd> Confirm
        </span>
        <span className="key-hint">
          <kbd>n</kbd> Reject
        </span>
        <span className="key-hint">
          <kbd>1-4</kbd> Tabs
        </span>
        <span className="key-hint">
          <kbd>?</kbd> Help
        </span>
      </div>

      <style jsx>{`
        .command-page {
          flex: 1;
          display: flex;
          flex-direction: column;
          gap: 0.75rem;
          padding: 1rem;
          overflow: auto;
        }
        .command-row {
          display: flex;
          gap: 0.75rem;
        }
        .top-row {
          flex-shrink: 0;
        }
        .command-col {
          flex: 1;
          min-width: 0;
        }
        .sparkline-row {
          flex-shrink: 0;
        }
        .bottom-row {
          flex: 1;
          min-height: 0;
        }
        .positions-section {
          flex: 1.5;
          min-width: 0;
          overflow: hidden;
          display: flex;
          flex-direction: column;
        }
        .proposals-section {
          flex: 1;
          min-width: 300px;
          max-width: 400px;
          overflow: hidden;
          display: flex;
          flex-direction: column;
        }
        .proposals-section :global(.terminal-panel) {
          display: flex;
          flex-direction: column;
          flex: 1;
          overflow: hidden;
        }
        .proposals-section :global(.terminal-panel-content) {
          flex: 1;
          overflow: auto;
        }
        .proposals-list {
          display: flex;
          flex-direction: column;
          gap: 0.5rem;
        }
        .filter-buttons {
          display: flex;
          gap: 0.25rem;
        }
        .filter-btn {
          padding: 0.125rem 0.375rem;
          background: transparent;
          border: 1px solid var(--border-color, #333333);
          color: var(--text-dim, #666666);
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.625rem;
          text-transform: uppercase;
          cursor: pointer;
          transition: all 0.15s ease;
        }
        .filter-btn:hover {
          border-color: var(--terminal-green-dim, #00cc33);
          color: var(--text-primary, #e0e0e0);
        }
        .filter-btn.active {
          border-color: var(--terminal-green, #00ff41);
          color: var(--terminal-green, #00ff41);
          background-color: rgba(0, 255, 65, 0.1);
        }
        .empty-state {
          display: flex;
          align-items: center;
          justify-content: center;
          padding: 1.5rem;
          text-align: center;
        }
        .keyboard-bar {
          display: flex;
          justify-content: center;
          gap: 1.5rem;
          padding: 0.5rem 1rem;
          background-color: var(--bg-secondary, #111111);
          border-top: 1px solid var(--border-color, #333333);
          flex-shrink: 0;
        }
        .key-hint {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.75rem;
          color: var(--text-dim, #666666);
          display: flex;
          align-items: center;
          gap: 0.25rem;
        }
        .key-hint kbd {
          display: inline-block;
          padding: 0.125rem 0.375rem;
          font-size: 0.75rem;
          background-color: var(--bg-secondary, #111111);
          border: 1px solid var(--border-color, #333333);
          border-radius: 2px;
          color: var(--terminal-green, #00ff41);
        }
      `}</style>
    </div>
  );
}
