'use client';

import { useState, useEffect } from 'react';
import { TerminalFrame } from '@/components/layout/TerminalFrame';
import { Header } from '@/components/layout/Header';
import { Navigation } from '@/components/layout/Navigation';
import { StatusBar } from '@/components/layout/StatusBar';
import { PositionsTable } from '@/components/positions/PositionsTable';
import { PositionAlerts } from '@/components/positions/PositionAlerts';
import { useWebSocket } from '@/hooks/useWebSocket';
import { usePortfolioStore } from '@/stores/portfolioStore';
import { useSystemStore } from '@/stores/systemStore';
import type { Position } from '@/types/trading';
import type { WSMessage } from '@/types/websocket';

export default function PositionsPage() {
  const [selectedPosition, setSelectedPosition] = useState<Position | null>(null);

  const updatePortfolio = usePortfolioStore((state) => state.updatePortfolio);
  const updatePosition = usePortfolioStore((state) => state.updatePosition);
  const removePosition = usePortfolioStore((state) => state.removePosition);
  const setPositions = usePortfolioStore((state) => state.setPositions);
  const updateStatus = useSystemStore((state) => state.updateStatus);
  const addAlert = useSystemStore((state) => state.addAlert);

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
        // Add alert for closed position
        addAlert({
          id: `close-${message.data.symbol}-${Date.now()}`,
          type: 'SIGNAL',
          symbol: message.data.symbol,
          message: `Position closed at $${message.data.exitPrice.toFixed(2)} | P&L: ${message.data.pnl >= 0 ? '+' : ''}$${message.data.pnl.toFixed(2)}`,
          level: message.data.pnl >= 0 ? 'info' : 'warning',
          timestamp: new Date().toISOString(),
        });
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
      subscribe(['portfolio', 'positions', 'system']);
    }
  }, [isConnected, subscribe]);

  return (
    <TerminalFrame>
      <Header />
      <Navigation />

      <div className="positions-content">
        <div className="positions-main">
          <PositionsTable onSelectPosition={setSelectedPosition} />
        </div>
        <div className="positions-sidebar">
          <PositionAlerts selectedPosition={selectedPosition} />
        </div>
      </div>

      <StatusBar />

      <style jsx>{`
        .positions-content {
          flex: 1;
          display: flex;
          gap: 1rem;
          padding: 1rem;
          overflow: hidden;
        }
        .positions-main {
          flex: 2;
          min-width: 0;
          overflow: auto;
        }
        .positions-sidebar {
          flex: 1;
          min-width: 280px;
          max-width: 350px;
        }
      `}</style>
    </TerminalFrame>
  );
}
