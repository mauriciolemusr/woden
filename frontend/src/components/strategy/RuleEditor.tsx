'use client';

import React, { useState } from 'react';
import { TerminalPanel, TerminalCard } from '@/components/shared/TerminalPanel';
import { TerminalText } from '@/components/shared/TerminalText';
import { TerminalButton } from '@/components/shared/TerminalButton';
import { TerminalInput, TerminalSelect, TerminalTextarea } from '@/components/shared/TerminalInput';
import type { Rule } from '@/stores/strategyStore';

interface RuleEditorProps {
  rules: Rule[];
  selectedRuleId: string | null;
  onSelectRule: (id: string | null) => void;
  onAddRule: (rule: Omit<Rule, 'id' | 'createdAt'>) => void;
  onUpdateRule: (id: string, updates: Partial<Rule>) => void;
  onDeleteRule: (id: string) => void;
  onToggleRule: (id: string) => void;
}

const RULE_TYPES = [
  { value: 'risk', label: 'Risk Management' },
  { value: 'timing', label: 'Timing' },
  { value: 'execution', label: 'Execution' },
  { value: 'strategy', label: 'Strategy' },
];

/**
 * RuleEditor - Trading rules management component
 * Allows viewing, adding, editing, and toggling trading rules
 */
export function RuleEditor({
  rules,
  selectedRuleId,
  onSelectRule,
  onAddRule,
  onUpdateRule,
  onDeleteRule,
  onToggleRule,
}: RuleEditorProps) {
  const [isAdding, setIsAdding] = useState(false);
  const [isEditing, setIsEditing] = useState(false);
  const [newRule, setNewRule] = useState({
    text: '',
    type: 'risk' as Rule['type'],
    active: true,
  });

  const selectedRule = rules.find((r) => r.id === selectedRuleId);

  const handleAddRule = () => {
    if (!newRule.text.trim()) return;

    onAddRule({
      text: newRule.text.trim(),
      type: newRule.type,
      active: newRule.active,
    });

    setNewRule({ text: '', type: 'risk', active: true });
    setIsAdding(false);
  };

  const handleUpdateRule = () => {
    if (!selectedRule || !newRule.text.trim()) return;

    onUpdateRule(selectedRule.id, {
      text: newRule.text.trim(),
      type: newRule.type,
    });

    setIsEditing(false);
  };

  const startEditing = () => {
    if (!selectedRule) return;
    setNewRule({
      text: selectedRule.text,
      type: selectedRule.type,
      active: selectedRule.active,
    });
    setIsEditing(true);
  };

  const cancelEdit = () => {
    setIsEditing(false);
    setIsAdding(false);
    setNewRule({ text: '', type: 'risk', active: true });
  };

  const getRuleTypeLabel = (type: Rule['type']) => {
    return RULE_TYPES.find((t) => t.value === type)?.label || type;
  };

  const getRuleTypeColor = (type: Rule['type']) => {
    switch (type) {
      case 'risk':
        return 'var(--color-loss)';
      case 'timing':
        return 'var(--terminal-amber)';
      case 'execution':
        return 'var(--terminal-green)';
      case 'strategy':
        return 'var(--text-primary)';
      default:
        return 'var(--text-dim)';
    }
  };

  return (
    <div className="rule-editor">
      {/* Rules List */}
      <TerminalPanel
        title={`TRADING RULES (${rules.length})`}
        headerActions={
          <TerminalButton
            size="sm"
            variant="ghost"
            onClick={() => setIsAdding(true)}
            disabled={isAdding || isEditing}
          >
            + Add
          </TerminalButton>
        }
      >
        <div className="rules-list">
          {rules.length === 0 ? (
            <div className="empty-state">
              <TerminalText dim>No rules defined</TerminalText>
            </div>
          ) : (
            rules.map((rule) => (
              <div
                key={rule.id}
                className={`rule-item ${selectedRuleId === rule.id ? 'selected' : ''} ${!rule.active ? 'inactive' : ''}`}
                onClick={() => onSelectRule(rule.id)}
              >
                <div className="rule-header">
                  <span
                    className="rule-type-badge"
                    style={{ borderColor: getRuleTypeColor(rule.type), color: getRuleTypeColor(rule.type) }}
                  >
                    {getRuleTypeLabel(rule.type)}
                  </span>
                  <button
                    className={`rule-toggle ${rule.active ? 'active' : ''}`}
                    onClick={(e) => {
                      e.stopPropagation();
                      onToggleRule(rule.id);
                    }}
                  >
                    {rule.active ? '●' : '○'}
                  </button>
                </div>
                <div className="rule-text">{rule.text}</div>
              </div>
            ))
          )}
        </div>
      </TerminalPanel>

      {/* Add/Edit Form */}
      {(isAdding || isEditing) && (
        <TerminalPanel title={isAdding ? 'ADD NEW RULE' : 'EDIT RULE'}>
          <div className="rule-form">
            <TerminalTextarea
              label="Rule Text"
              value={newRule.text}
              onChange={(e) => setNewRule({ ...newRule, text: e.target.value })}
              placeholder="Enter the trading rule..."
              rows={3}
            />
            <TerminalSelect
              label="Rule Type"
              value={newRule.type}
              onChange={(e) => setNewRule({ ...newRule, type: e.target.value as Rule['type'] })}
              options={RULE_TYPES}
            />
            <div className="form-actions">
              <TerminalButton
                variant="primary"
                onClick={isAdding ? handleAddRule : handleUpdateRule}
              >
                {isAdding ? 'Add Rule' : 'Save Changes'}
              </TerminalButton>
              <TerminalButton variant="ghost" onClick={cancelEdit}>
                Cancel
              </TerminalButton>
            </div>
          </div>
        </TerminalPanel>
      )}

      {/* Selected Rule Details */}
      {selectedRule && !isEditing && (
        <TerminalPanel title="RULE DETAILS">
          <div className="rule-details">
            <div className="detail-row">
              <TerminalText dim>Type:</TerminalText>
              <span style={{ color: getRuleTypeColor(selectedRule.type) }}>
                {getRuleTypeLabel(selectedRule.type)}
              </span>
            </div>
            <div className="detail-row">
              <TerminalText dim>Status:</TerminalText>
              <TerminalText variant={selectedRule.active ? 'green' : 'dim'}>
                {selectedRule.active ? 'ACTIVE' : 'INACTIVE'}
              </TerminalText>
            </div>
            <div className="detail-row">
              <TerminalText dim>Created:</TerminalText>
              <TerminalText>{new Date(selectedRule.createdAt).toLocaleDateString()}</TerminalText>
            </div>
            {selectedRule.modifiedAt && (
              <div className="detail-row">
                <TerminalText dim>Modified:</TerminalText>
                <TerminalText>{new Date(selectedRule.modifiedAt).toLocaleDateString()}</TerminalText>
              </div>
            )}
            <div className="detail-text">
              <TerminalText>{selectedRule.text}</TerminalText>
            </div>
            <div className="detail-actions">
              <TerminalButton size="sm" onClick={startEditing}>
                Edit
              </TerminalButton>
              <TerminalButton
                size="sm"
                variant="danger"
                onClick={() => onDeleteRule(selectedRule.id)}
              >
                Delete
              </TerminalButton>
            </div>
          </div>
        </TerminalPanel>
      )}

      <style jsx>{`
        .rule-editor {
          display: flex;
          flex-direction: column;
          gap: 1rem;
        }

        .rules-list {
          display: flex;
          flex-direction: column;
          gap: 0.5rem;
          max-height: 400px;
          overflow-y: auto;
        }

        .rule-item {
          padding: 0.75rem;
          background-color: var(--bg-primary, #0a0a0a);
          border: 1px solid var(--border-color, #333333);
          cursor: pointer;
          transition: all 0.15s ease;
        }

        .rule-item:hover {
          border-color: var(--terminal-green-dim, #00cc33);
        }

        .rule-item.selected {
          border-color: var(--terminal-green, #00ff41);
          background-color: rgba(0, 255, 65, 0.05);
        }

        .rule-item.inactive {
          opacity: 0.6;
        }

        .rule-header {
          display: flex;
          justify-content: space-between;
          align-items: center;
          margin-bottom: 0.5rem;
        }

        .rule-type-badge {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.625rem;
          font-weight: 600;
          text-transform: uppercase;
          letter-spacing: 0.05em;
          padding: 0.125rem 0.375rem;
          border: 1px solid;
        }

        .rule-toggle {
          background: none;
          border: none;
          cursor: pointer;
          font-size: 0.875rem;
          color: var(--text-dim, #666666);
          transition: color 0.15s ease;
        }

        .rule-toggle.active {
          color: var(--terminal-green, #00ff41);
        }

        .rule-toggle:hover {
          color: var(--terminal-amber, #ffb000);
        }

        .rule-text {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.8125rem;
          color: var(--text-primary, #e0e0e0);
          line-height: 1.4;
        }

        .rule-form {
          display: flex;
          flex-direction: column;
          gap: 1rem;
        }

        .form-actions {
          display: flex;
          gap: 0.75rem;
        }

        .rule-details {
          display: flex;
          flex-direction: column;
          gap: 0.75rem;
        }

        .detail-row {
          display: flex;
          gap: 0.75rem;
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.875rem;
        }

        .detail-text {
          padding: 0.75rem;
          background-color: var(--bg-primary, #0a0a0a);
          border: 1px solid var(--border-color, #333333);
          font-size: 0.875rem;
          line-height: 1.5;
        }

        .detail-actions {
          display: flex;
          gap: 0.5rem;
          padding-top: 0.5rem;
        }

        .empty-state {
          padding: 2rem;
          text-align: center;
        }
      `}</style>
    </div>
  );
}

export default RuleEditor;
