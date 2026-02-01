'use client';

// Force dynamic rendering to prevent SSG issues with client-side stores
export const dynamic = 'force-dynamic';

import { useState, useEffect } from 'react';
import { TradeHistoryTable } from '@/components/history/TradeHistoryTable';
import { HistoryStatsPanel } from '@/components/history/HistoryStats';
import { CumulativePnLChart } from '@/components/history/CumulativePnLChart';
import { useWebSocket } from '@/hooks/useWebSocket';
import { usePortfolioStore } from '@/stores/portfolioStore';
import { useSystemStore } from '@/stores/systemStore';
import type { Trade, HistoryFilter } from '@/types/trading';
import type { WSMessage } from '@/types/websocket';

export default function HistoryPage() {
  const [filter, setFilter] = useState<HistoryFilter>({});

  const recentTrades = usePortfolioStore((state) => state.recentTrades);
  const addTrade = usePortfolioStore((state) => state.addTrade);
  const updateStatus = useSystemStore((state) => state.updateStatus);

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
    <div className="history-content">
      <div className="history-main">
        <TradeHistoryTable
          trades={recentTrades}
          filter={filter}
          onFilterChange={setFilter}
        />
      </div>
      <div className="history-sidebar">
        <HistoryStatsPanel trades={recentTrades} />
        <div className="chart-section">
          <CumulativePnLChart trades={recentTrades} />
        </div>
      </div>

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
    </div>
  );
}
