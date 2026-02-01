'use client';

// Force dynamic rendering to prevent SSG issues with client-side stores
export const dynamic = 'force-dynamic';

import React, { useState, useEffect, useCallback } from 'react';
import { TerminalPanel } from '@/components/shared/TerminalPanel';
import { TerminalText } from '@/components/shared/TerminalText';
import { TradeHistoryTable } from '@/components/history/TradeHistoryTable';
import { HistoryStatsPanel } from '@/components/history/HistoryStats';
import { CumulativePnLChart } from '@/components/history/CumulativePnLChart';
import { StrategyConfidence } from '@/components/strategy/StrategyConfidence';
import { EvolutionTimeline } from '@/components/strategy/EvolutionTimeline';
import { RuleEditor } from '@/components/strategy/RuleEditor';
import { SourcesPanel } from '@/components/sources/SourcesPanel';
import { usePortfolioStore } from '@/stores/portfolioStore';
import { useStrategyStore, Rule } from '@/stores/strategyStore';
import { useSystemStore } from '@/stores/systemStore';
import { useWebSocket } from '@/hooks/useWebSocket';
import type { HistoryFilter } from '@/types/trading';
import type { WSMessage } from '@/types/websocket';

type IntelTab = 'history' | 'strategy' | 'sources';

/**
 * IntelPage - Intelligence and analysis view
 * Consolidates trade history, strategy performance, and market sources
 */
export default function IntelPage() {
  const [activeTab, setActiveTab] = useState<IntelTab>('history');
  const [historyFilter, setHistoryFilter] = useState<HistoryFilter>({});

  // Store hooks
  const recentTrades = usePortfolioStore((state) => state.recentTrades);
  const addTrade = usePortfolioStore((state) => state.addTrade);
  const strategies = useStrategyStore((state) => state.strategies);
  const evolutionHistory = useStrategyStore((state) => state.evolutionHistory);
  const rules = useStrategyStore((state) => state.rules);
  const selectedRuleId = useStrategyStore((state) => state.selectedRuleId);
  const selectRule = useStrategyStore((state) => state.selectRule);
  const addRule = useStrategyStore((state) => state.addRule);
  const updateRule = useStrategyStore((state) => state.updateRule);
  const removeRule = useStrategyStore((state) => state.removeRule);
  const toggleRuleActive = useStrategyStore((state) => state.toggleRuleActive);
  const updateStatus = useSystemStore((state) => state.updateStatus);

  // Add rule handler
  const handleAddRule = useCallback((rule: Omit<Rule, 'id' | 'createdAt'>) => {
    const newRule: Rule = {
      ...rule,
      id: `rule_${Date.now()}`,
      createdAt: new Date().toISOString(),
    };
    addRule(newRule);
  }, [addRule]);

  // WebSocket message handler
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

  const { isConnected, subscribe, unsubscribe } = useWebSocket({
    onMessage: handleMessage,
    onConnect: () => {
      updateStatus({ wsConnected: true });
    },
    onDisconnect: () => {
      updateStatus({ wsConnected: false });
    },
  });

  // Subscribe to channels on mount
  useEffect(() => {
    if (isConnected) {
      subscribe(['trades', 'strategy', 'system']);
    }
    return () => {
      if (isConnected) {
        unsubscribe(['trades', 'strategy', 'system']);
      }
    };
  }, [isConnected, subscribe, unsubscribe]);

  return (
    <div className="intel-page">
      {/* Tab Navigation */}
      <div className="intel-tabs">
        <button
          className={`tab-btn ${activeTab === 'history' ? 'active' : ''}`}
          onClick={() => setActiveTab('history')}
        >
          HISTORY
        </button>
        <button
          className={`tab-btn ${activeTab === 'strategy' ? 'active' : ''}`}
          onClick={() => setActiveTab('strategy')}
        >
          STRATEGY
        </button>
        <button
          className={`tab-btn ${activeTab === 'sources' ? 'active' : ''}`}
          onClick={() => setActiveTab('sources')}
        >
          SOURCES
        </button>
      </div>

      {/* Tab Content */}
      <div className="intel-content">
        {/* History Tab */}
        {activeTab === 'history' && (
          <div className="history-view">
            <div className="history-main">
              <TradeHistoryTable
                trades={recentTrades}
                filter={historyFilter}
                onFilterChange={setHistoryFilter}
              />
            </div>
            <div className="history-sidebar">
              <HistoryStatsPanel trades={recentTrades} />
              <div className="chart-section">
                <CumulativePnLChart trades={recentTrades} />
              </div>
            </div>
          </div>
        )}

        {/* Strategy Tab */}
        {activeTab === 'strategy' && (
          <div className="strategy-view">
            <div className="strategy-main">
              <StrategyConfidence strategies={strategies} />
              <RuleEditor
                rules={rules}
                selectedRuleId={selectedRuleId}
                onSelectRule={selectRule}
                onAddRule={handleAddRule}
                onUpdateRule={updateRule}
                onDeleteRule={removeRule}
                onToggleRule={toggleRuleActive}
              />
            </div>
            <div className="strategy-sidebar">
              <EvolutionTimeline events={evolutionHistory} maxEvents={10} />
            </div>
          </div>
        )}

        {/* Sources Tab */}
        {activeTab === 'sources' && (
          <div className="sources-view">
            <SourcesPanel />
          </div>
        )}
      </div>

      {/* Keyboard hints */}
      <div className="keyboard-bar">
        <span className="key-hint">
          <kbd>1</kbd> History
        </span>
        <span className="key-hint">
          <kbd>2</kbd> Strategy
        </span>
        <span className="key-hint">
          <kbd>3</kbd> Sources
        </span>
        <span className="key-hint">
          <kbd>j/k</kbd> Navigate
        </span>
      </div>

      <style jsx>{`
        .intel-page {
          flex: 1;
          display: flex;
          flex-direction: column;
          overflow: hidden;
        }

        .intel-tabs {
          display: flex;
          gap: 0.5rem;
          padding: 0.5rem 1rem;
          background-color: var(--bg-secondary, #111111);
          border-bottom: 1px solid var(--border-color, #333333);
        }

        .tab-btn {
          background: none;
          border: 1px solid transparent;
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.8125rem;
          color: var(--text-dim, #666666);
          padding: 0.375rem 0.75rem;
          cursor: pointer;
          transition: all 0.15s ease;
        }

        .tab-btn:hover {
          color: var(--terminal-green, #00ff41);
          border-color: var(--terminal-green-dim, #00cc33);
        }

        .tab-btn.active {
          color: var(--terminal-amber, #ffb000);
          border-color: var(--terminal-amber, #ffb000);
          background-color: rgba(255, 176, 0, 0.1);
        }

        .intel-content {
          flex: 1;
          overflow: hidden;
          padding: 1rem;
        }

        /* History View */
        .history-view {
          display: flex;
          gap: 1rem;
          height: 100%;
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
          overflow: auto;
        }

        .chart-section {
          flex: 1;
          min-height: 200px;
        }

        /* Strategy View */
        .strategy-view {
          display: grid;
          grid-template-columns: 1fr 1fr;
          gap: 1rem;
          height: 100%;
          overflow: hidden;
        }

        .strategy-main,
        .strategy-sidebar {
          overflow: auto;
        }

        /* Sources View */
        .sources-view {
          height: 100%;
          overflow: hidden;
        }

        /* Keyboard Bar */
        .keyboard-bar {
          display: flex;
          justify-content: center;
          gap: 1.5rem;
          padding: 0.5rem 1rem;
          background-color: var(--bg-secondary, #111111);
          border-top: 1px solid var(--border-color, #333333);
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

        @media (max-width: 768px) {
          .history-view {
            flex-direction: column;
          }

          .history-sidebar {
            max-width: none;
            max-height: 300px;
          }

          .strategy-view {
            grid-template-columns: 1fr;
          }
        }
      `}</style>
    </div>
  );
}
