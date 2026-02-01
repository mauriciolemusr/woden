'use client';

import { useEffect } from 'react';
import { TerminalFrame } from '@/components/layout/TerminalFrame';
import { Header } from '@/components/layout/Header';
import { Navigation } from '@/components/layout/Navigation';
import { StatusBar } from '@/components/layout/StatusBar';
import { PortfolioSummary } from '@/components/dashboard/PortfolioSummary';
import { ActiveProposals } from '@/components/dashboard/ActiveProposals';
import { RecentTrades } from '@/components/dashboard/RecentTrades';
import { SystemStatus } from '@/components/dashboard/SystemStatus';
import { PnLSparkline } from '@/components/dashboard/PnLSparkline';
import { useWebSocket } from '@/hooks/useWebSocket';
import { usePortfolioStore } from '@/stores/portfolioStore';
import { useProposalStore } from '@/stores/proposalStore';
import { useSystemStore } from '@/stores/systemStore';
import type { WSMessage } from '@/types/websocket';

export default function DashboardPage() {
  const updatePortfolio = usePortfolioStore((state) => state.updatePortfolio);
  const updatePosition = usePortfolioStore((state) => state.updatePosition);
  const addTrade = usePortfolioStore((state) => state.addTrade);
  const addProposal = useProposalStore((state) => state.addProposal);
  const updateProposal = useProposalStore((state) => state.updateProposal);
  const removeProposal = useProposalStore((state) => state.removeProposal);
  const updateStatus = useSystemStore((state) => state.updateStatus);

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
          marketValue: 0,
          costBasis: 0,
          dayPnl: 0,
          dayPnlPercent: 0,
          stopLoss: null,
          takeProfit: null,
          strategy: '',
          openedAt: '',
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
    }
  };

  const { isConnected, subscribe } = useWebSocket({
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

  return (
    <TerminalFrame>
      <Header />
      <Navigation />

      <div className="dashboard-content">
        {/* Top row: Portfolio, Proposals, System Status */}
        <div className="dashboard-row top-row">
          <div className="dashboard-col">
            <PortfolioSummary />
          </div>
          <div className="dashboard-col">
            <ActiveProposals />
          </div>
          <div className="dashboard-col">
            <SystemStatus />
          </div>
        </div>

        {/* Middle row: P&L Sparkline */}
        <div className="dashboard-row sparkline-row">
          <PnLSparkline />
        </div>

        {/* Bottom row: Recent Trades */}
        <div className="dashboard-row trades-row">
          <RecentTrades />
        </div>
      </div>

      <StatusBar />

      <style jsx>{`
        .dashboard-content {
          flex: 1;
          display: flex;
          flex-direction: column;
          gap: 1rem;
          padding: 1rem;
          overflow: auto;
        }
        .dashboard-row {
          display: flex;
          gap: 1rem;
        }
        .top-row {
          flex-shrink: 0;
        }
        .dashboard-col {
          flex: 1;
          min-width: 0;
        }
        .sparkline-row {
          flex-shrink: 0;
        }
        .trades-row {
          flex: 1;
          min-height: 0;
        }
      `}</style>
    </TerminalFrame>
  );
}
