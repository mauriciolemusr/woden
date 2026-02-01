'use client';

// Force dynamic rendering to prevent SSG issues with client-side stores
export const dynamic = 'force-dynamic';

import React, { useCallback } from 'react';
import { TerminalPanel } from '@/components/shared/TerminalPanel';
import { TerminalText } from '@/components/shared/TerminalText';
import { ConfidenceBar } from '@/components/shared/ConfidenceBar';
import { RuleEditor } from '@/components/strategy/RuleEditor';
import { StrategyConfidence } from '@/components/strategy/StrategyConfidence';
import { EvolutionTimeline } from '@/components/strategy/EvolutionTimeline';
import { useStrategyStore, Rule } from '@/stores/strategyStore';
import { useWebSocket } from '@/hooks/useWebSocket';
import type { WSMessage } from '@/types/websocket';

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
    addRule,
    updateRule,
    removeRule,
    selectRule,
    toggleRuleActive,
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
    </div>
  );
}
