'use client';

import { useState, useEffect } from 'react';
import { TerminalFrame } from '@/components/layout/TerminalFrame';
import { Header } from '@/components/layout/Header';
import { Navigation } from '@/components/layout/Navigation';
import { StatusBar } from '@/components/layout/StatusBar';
import { TradeHistoryTable } from '@/components/history/TradeHistoryTable';
import { HistoryStatsPanel } from '@/components/history/HistoryStats';
import { CumulativePnLChart } from '@/components/history/CumulativePnLChart';
import { useWebSocket } from '@/hooks/useWebSocket';
import { usePortfolioStore } from '@/stores/portfolioStore';
import { useSystemStore } from '@/stores/systemStore';
import type { Trade, HistoryFilter } from '@/types/trading';
import type { WSMessage } from '@/types/websocket';

// Mock data for development - will be replaced with WebSocket data
const MOCK_TRADES: Trade[] = [
  {
    id: '1',
    symbol: 'MSFT',
    side: 'SELL',
    quantity: 25,
    price: 412.30,
    pnl: 312.50,
    pnlPercent: 1.2,
    strategy: 'momentum_breakout',
    executedAt: new Date(Date.now() - 3600000).toISOString(),
  },
  {
    id: '2',
    symbol: 'GOOGL',
    side: 'BUY',
    quantity: 10,
    price: 151.20,
    pnl: 0,
    pnlPercent: 0,
    strategy: 'mean_reversion',
    executedAt: new Date(Date.now() - 7200000).toISOString(),
  },
  {
    id: '3',
    symbol: 'NVDA',
    side: 'SELL',
    quantity: 15,
    price: 892.40,
    pnl: 847.25,
    pnlPercent: 2.8,
    strategy: 'momentum_breakout',
    executedAt: new Date(Date.now() - 86400000).toISOString(),
  },
  {
    id: '4',
    symbol: 'AAPL',
    side: 'SELL',
    quantity: 30,
    price: 178.50,
    pnl: -125.40,
    pnlPercent: -0.8,
    strategy: 'support_bounce',
    executedAt: new Date(Date.now() - 172800000).toISOString(),
  },
  {
    id: '5',
    symbol: 'TSLA',
    side: 'SELL',
    quantity: 20,
    price: 245.80,
    pnl: 523.60,
    pnlPercent: 3.2,
    strategy: 'mean_reversion',
    executedAt: new Date(Date.now() - 259200000).toISOString(),
  },
  {
    id: '6',
    symbol: 'AMD',
    side: 'SELL',
    quantity: 50,
    price: 142.30,
    pnl: -210.50,
    pnlPercent: -1.5,
    strategy: 'momentum_breakout',
    executedAt: new Date(Date.now() - 345600000).toISOString(),
  },
  {
    id: '7',
    symbol: 'META',
    side: 'SELL',
    quantity: 12,
    price: 502.40,
    pnl: 445.20,
    pnlPercent: 2.1,
    strategy: 'support_bounce',
    executedAt: new Date(Date.now() - 432000000).toISOString(),
  },
];

export default function HistoryPage() {
  const [filter, setFilter] = useState<HistoryFilter>({});
  const [trades, setTrades] = useState<Trade[]>(MOCK_TRADES);

  const recentTrades = usePortfolioStore((state) => state.recentTrades);
  const addTrade = usePortfolioStore((state) => state.addTrade);
  const updateStatus = useSystemStore((state) => state.updateStatus);

  // Combine mock data with store trades for demo
  const allTrades = [...trades, ...recentTrades];

  const handleMessage = (message: WSMessage) => {
    switch (message.type) {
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
      subscribe(['trades', 'system']);
    }
  }, [isConnected, subscribe]);

  return (
    <TerminalFrame>
      <Header />
      <Navigation />

      <div className="history-content">
        <div className="history-main">
          <TradeHistoryTable
            trades={allTrades}
            filter={filter}
            onFilterChange={setFilter}
          />
        </div>
        <div className="history-sidebar">
          <HistoryStatsPanel trades={allTrades} />
          <div className="chart-section">
            <CumulativePnLChart trades={allTrades} />
          </div>
        </div>
      </div>

      <StatusBar />

      <style jsx>{`
        .history-content {
          flex: 1;
          display: flex;
          gap: 1rem;
          padding: 1rem;
          overflow: hidden;
        }
        .history-main {
          flex: 2;
          min-width: 0;
          overflow: hidden;
          display: flex;
          flex-direction: column;
        }
        .history-sidebar {
          flex: 1;
          min-width: 280px;
          max-width: 400px;
          display: flex;
          flex-direction: column;
          gap: 1rem;
        }
        .chart-section {
          flex: 1;
          min-height: 0;
        }
      `}</style>
    </TerminalFrame>
  );
}
