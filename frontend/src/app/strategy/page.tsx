'use client';

import React, { useEffect, useCallback } from 'react';
import { TerminalFrame } from '@/components/layout/TerminalFrame';
import { Header } from '@/components/layout/Header';
import { Navigation } from '@/components/layout/Navigation';
import { StatusBar } from '@/components/layout/StatusBar';
import { TerminalPanel } from '@/components/shared/TerminalPanel';
import { TerminalText } from '@/components/shared/TerminalText';
import { ConfidenceBar } from '@/components/shared/ConfidenceBar';
import { RuleEditor } from '@/components/strategy/RuleEditor';
import { StrategyConfidence } from '@/components/strategy/StrategyConfidence';
import { EvolutionTimeline } from '@/components/strategy/EvolutionTimeline';
import { useStrategyStore, Rule } from '@/stores/strategyStore';
import { useWebSocket } from '@/hooks/useWebSocket';
import type { WSMessage } from '@/types/websocket';

// Mock data for demonstration
const MOCK_RULES: Rule[] = [
  {
    id: 'rule_001',
    text: 'Never risk more than 2% of portfolio on a single trade',
    type: 'risk',
    active: true,
    createdAt: '2024-01-01T00:00:00Z',
  },
  {
    id: 'rule_002',
    text: 'Always use stop losses - no exceptions',
    type: 'risk',
    active: true,
    createdAt: '2024-01-01T00:00:00Z',
  },
  {
    id: 'rule_003',
    text: 'No trading in first 15 minutes after market open',
    type: 'timing',
    active: true,
    createdAt: '2024-01-01T00:00:00Z',
  },
  {
    id: 'rule_004',
    text: 'Cut losses quickly, let winners run',
    type: 'execution',
    active: true,
    createdAt: '2024-01-01T00:00:00Z',
  },
];

const MOCK_STRATEGIES = [
  {
    name: 'momentum_breakout',
    confidence: 0.71,
    totalTrades: 18,
    wins: 12,
    losses: 6,
    avgWin: 287.50,
    avgLoss: -142.30,
    profitFactor: 2.01,
    lastUpdated: '2024-01-15T09:42:00Z',
  },
  {
    name: 'mean_reversion',
    confidence: 0.78,
    totalTrades: 18,
    wins: 14,
    losses: 4,
    avgWin: 195.20,
    avgLoss: -98.40,
    profitFactor: 2.47,
    lastUpdated: '2024-01-15T09:42:00Z',
  },
  {
    name: 'support_bounce',
    confidence: 0.65,
    totalTrades: 14,
    wins: 10,
    losses: 4,
    avgWin: 234.60,
    avgLoss: -156.80,
    profitFactor: 1.87,
    lastUpdated: '2024-01-14T15:58:00Z',
  },
];

const MOCK_EVOLUTION_EVENTS = [
  {
    id: 'evt_001',
    type: 'CONFIDENCE_UPDATED' as const,
    description: 'Mean reversion strategy confidence increased from 72% to 78% based on recent performance',
    timestamp: new Date(Date.now() - 3600000).toISOString(),
    details: { oldValue: 0.72, newValue: 0.78, reason: 'Win streak' },
  },
  {
    id: 'evt_002',
    type: 'TRAIT_ADJUSTED' as const,
    description: 'Patience trait increased slightly after successful longer hold periods',
    timestamp: new Date(Date.now() - 86400000).toISOString(),
    details: { trait: 'patience', change: '+0.05' },
  },
  {
    id: 'evt_003',
    type: 'RULE_ADDED' as const,
    description: 'Added new rule: Reduce position size during earnings week',
    timestamp: new Date(Date.now() - 172800000).toISOString(),
  },
];

const MOCK_PERSONA = {
  name: 'Woden',
  version: 3,
  traits: {
    riskTolerance: 0.5,
    patience: 0.7,
    adaptability: 0.6,
    confidenceThreshold: 0.7,
  },
  tradingStyle: {
    preferredTimeframe: 'swing',
    maxPositions: 5,
    positionSizePct: 0.05,
    preferredSectors: ['tech', 'healthcare'],
  },
};

/**
 * StrategyPage - Strategy management and persona evolution view
 * Shows trading rules, strategy confidence, and evolution timeline
 */
export default function StrategyPage() {
  const {
    rules,
    selectedRuleId,
    strategies,
    evolutionHistory,
    persona,
    setRules,
    addRule,
    updateRule,
    removeRule,
    selectRule,
    toggleRuleActive,
    setStrategies,
    setEvolutionHistory,
    setPersona,
  } = useStrategyStore();

  const { isConnected } = useWebSocket({
    onMessage: handleWebSocketMessage,
  });

  // Handle WebSocket messages
  function handleWebSocketMessage(message: WSMessage) {
    switch (message.type) {
      case 'strategy.update':
        // Update strategy confidence from server
        break;
      case 'persona.evolution':
        // Add evolution event
        break;
    }
  }

  // Load initial data
  useEffect(() => {
    // In real implementation, this would come from WebSocket or API
    if (rules.length === 0) {
      setRules(MOCK_RULES);
    }
    if (strategies.length === 0) {
      setStrategies(MOCK_STRATEGIES);
    }
    if (evolutionHistory.length === 0) {
      setEvolutionHistory(MOCK_EVOLUTION_EVENTS);
    }
    if (!persona) {
      setPersona(MOCK_PERSONA);
    }
  }, [rules.length, strategies.length, evolutionHistory.length, persona, setRules, setStrategies, setEvolutionHistory, setPersona]);

  // Add rule handler
  const handleAddRule = useCallback((rule: Omit<Rule, 'id' | 'createdAt'>) => {
    const newRule: Rule = {
      ...rule,
      id: `rule_${Date.now()}`,
      createdAt: new Date().toISOString(),
    };
    addRule(newRule);
  }, [addRule]);

  return (
    <TerminalFrame>
      <Header />
      <Navigation />

      <div className="strategy-page">
        <div className="strategy-content">
          {/* Left Column: Rules and Persona */}
          <div className="left-column">
            {/* Persona Overview */}
            {persona && (
              <TerminalPanel title={`PERSONA: ${persona.name.toUpperCase()} v${persona.version}`}>
                <div className="persona-traits">
                  <div className="trait-item">
                    <span className="trait-label">Risk Tolerance</span>
                    <ConfidenceBar value={persona.traits.riskTolerance} maxValue={1} showValue size="sm" />
                  </div>
                  <div className="trait-item">
                    <span className="trait-label">Patience</span>
                    <ConfidenceBar value={persona.traits.patience} maxValue={1} showValue size="sm" />
                  </div>
                  <div className="trait-item">
                    <span className="trait-label">Adaptability</span>
                    <ConfidenceBar value={persona.traits.adaptability} maxValue={1} showValue size="sm" />
                  </div>
                  <div className="trait-item">
                    <span className="trait-label">Confidence Threshold</span>
                    <ConfidenceBar value={persona.traits.confidenceThreshold} maxValue={1} showValue size="sm" />
                  </div>
                </div>
                <div className="persona-style">
                  <div className="style-row">
                    <TerminalText dim>Timeframe:</TerminalText>
                    <TerminalText>{persona.tradingStyle.preferredTimeframe}</TerminalText>
                  </div>
                  <div className="style-row">
                    <TerminalText dim>Max Positions:</TerminalText>
                    <TerminalText>{persona.tradingStyle.maxPositions}</TerminalText>
                  </div>
                  <div className="style-row">
                    <TerminalText dim>Position Size:</TerminalText>
                    <TerminalText>{(persona.tradingStyle.positionSizePct * 100).toFixed(0)}%</TerminalText>
                  </div>
                  <div className="style-row">
                    <TerminalText dim>Sectors:</TerminalText>
                    <TerminalText>{persona.tradingStyle.preferredSectors.join(', ')}</TerminalText>
                  </div>
                </div>
              </TerminalPanel>
            )}

            {/* Rules Editor */}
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

          {/* Right Column: Strategies and Evolution */}
          <div className="right-column">
            {/* Strategy Confidence */}
            <StrategyConfidence strategies={strategies} />

            {/* Evolution Timeline */}
            <EvolutionTimeline events={evolutionHistory} maxEvents={10} />
          </div>
        </div>
      </div>

      <StatusBar />

      <style jsx>{`
        .strategy-page {
          flex: 1;
          display: flex;
          flex-direction: column;
          overflow: hidden;
        }

        .strategy-content {
          flex: 1;
          display: grid;
          grid-template-columns: 1fr 1fr;
          gap: 1rem;
          padding: 1rem;
          overflow: hidden;
        }

        .left-column,
        .right-column {
          display: flex;
          flex-direction: column;
          gap: 1rem;
          overflow: auto;
        }

        .persona-traits {
          display: flex;
          flex-direction: column;
          gap: 0.75rem;
          margin-bottom: 1rem;
        }

        .trait-item {
          display: flex;
          flex-direction: column;
          gap: 0.25rem;
        }

        .trait-label {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.75rem;
          color: var(--text-dim, #666666);
          text-transform: uppercase;
          letter-spacing: 0.05em;
        }

        .persona-style {
          display: flex;
          flex-direction: column;
          gap: 0.375rem;
          padding-top: 0.75rem;
          border-top: 1px solid var(--border-color, #333333);
        }

        .style-row {
          display: flex;
          justify-content: space-between;
          font-size: 0.8125rem;
        }
      `}</style>
    </TerminalFrame>
  );
}
