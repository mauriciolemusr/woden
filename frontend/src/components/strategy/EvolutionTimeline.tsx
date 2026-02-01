'use client';

import React from 'react';
import { TerminalPanel } from '@/components/shared/TerminalPanel';
import { TerminalText } from '@/components/shared/TerminalText';
import type { EvolutionEvent } from '@/stores/strategyStore';

interface EvolutionTimelineProps {
  events: EvolutionEvent[];
  maxEvents?: number;
}

/**
 * EvolutionTimeline - Displays history of persona/strategy evolution events
 * Shows when rules were added/modified/removed and trait adjustments
 */
export function EvolutionTimeline({ events, maxEvents = 20 }: EvolutionTimelineProps) {
  const displayEvents = events.slice(0, maxEvents);

  const getEventIcon = (type: EvolutionEvent['type']) => {
    switch (type) {
      case 'RULE_ADDED':
        return '+';
      case 'RULE_MODIFIED':
        return '~';
      case 'RULE_REMOVED':
        return '-';
      case 'TRAIT_ADJUSTED':
        return '◆';
      case 'CONFIDENCE_UPDATED':
        return '↑';
      default:
        return '•';
    }
  };

  const getEventColor = (type: EvolutionEvent['type']) => {
    switch (type) {
      case 'RULE_ADDED':
        return 'var(--terminal-green)';
      case 'RULE_MODIFIED':
        return 'var(--terminal-amber)';
      case 'RULE_REMOVED':
        return 'var(--color-loss)';
      case 'TRAIT_ADJUSTED':
        return 'var(--terminal-amber)';
      case 'CONFIDENCE_UPDATED':
        return 'var(--terminal-green)';
      default:
        return 'var(--text-dim)';
    }
  };

  const getEventLabel = (type: EvolutionEvent['type']) => {
    switch (type) {
      case 'RULE_ADDED':
        return 'Rule Added';
      case 'RULE_MODIFIED':
        return 'Rule Modified';
      case 'RULE_REMOVED':
        return 'Rule Removed';
      case 'TRAIT_ADJUSTED':
        return 'Trait Adjusted';
      case 'CONFIDENCE_UPDATED':
        return 'Confidence Updated';
      default:
        return 'Event';
    }
  };

  const formatTime = (timestamp: string) => {
    const date = new Date(timestamp);
    const now = new Date();
    const diffMs = now.getTime() - date.getTime();
    const diffMins = Math.floor(diffMs / 60000);
    const diffHours = Math.floor(diffMs / 3600000);
    const diffDays = Math.floor(diffMs / 86400000);

    if (diffMins < 60) {
      return `${diffMins}m ago`;
    } else if (diffHours < 24) {
      return `${diffHours}h ago`;
    } else if (diffDays < 7) {
      return `${diffDays}d ago`;
    } else {
      return date.toLocaleDateString();
    }
  };

  return (
    <TerminalPanel title="EVOLUTION TIMELINE">
      <div className="timeline">
        {displayEvents.length === 0 ? (
          <div className="empty-state">
            <TerminalText dim>No evolution events yet</TerminalText>
            <TerminalText dim className="empty-hint">
              Events will appear as the persona learns and adapts
            </TerminalText>
          </div>
        ) : (
          displayEvents.map((event, index) => (
            <div key={event.id} className="timeline-item">
              <div className="timeline-line">
                <span
                  className="timeline-icon"
                  style={{ color: getEventColor(event.type) }}
                >
                  {getEventIcon(event.type)}
                </span>
                {index < displayEvents.length - 1 && (
                  <span className="timeline-connector" />
                )}
              </div>
              <div className="timeline-content">
                <div className="event-header">
                  <span
                    className="event-type"
                    style={{ color: getEventColor(event.type) }}
                  >
                    {getEventLabel(event.type)}
                  </span>
                  <span className="event-time">{formatTime(event.timestamp)}</span>
                </div>
                <div className="event-description">{event.description}</div>
                {event.details && Object.keys(event.details).length > 0 && (
                  <div className="event-details">
                    {Object.entries(event.details).map(([key, value]) => (
                      <span key={key} className="detail-item">
                        <span className="detail-key">{key}:</span>
                        <span className="detail-value">{String(value)}</span>
                      </span>
                    ))}
                  </div>
                )}
              </div>
            </div>
          ))
        )}

        {events.length > maxEvents && (
          <div className="timeline-more">
            <TerminalText dim>+ {events.length - maxEvents} more events</TerminalText>
          </div>
        )}
      </div>

      <style jsx>{`
        .timeline {
          display: flex;
          flex-direction: column;
        }

        .timeline-item {
          display: flex;
          gap: 0.75rem;
        }

        .timeline-line {
          display: flex;
          flex-direction: column;
          align-items: center;
          width: 20px;
        }

        .timeline-icon {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 1rem;
          font-weight: 700;
          line-height: 1;
        }

        .timeline-connector {
          flex: 1;
          width: 1px;
          min-height: 20px;
          background-color: var(--border-color, #333333);
          margin: 0.25rem 0;
        }

        .timeline-content {
          flex: 1;
          padding-bottom: 1rem;
        }

        .event-header {
          display: flex;
          justify-content: space-between;
          align-items: baseline;
          margin-bottom: 0.25rem;
        }

        .event-type {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.75rem;
          font-weight: 600;
          text-transform: uppercase;
          letter-spacing: 0.05em;
        }

        .event-time {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.6875rem;
          color: var(--text-dim, #666666);
        }

        .event-description {
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.8125rem;
          color: var(--text-primary, #e0e0e0);
          line-height: 1.4;
        }

        .event-details {
          display: flex;
          flex-wrap: wrap;
          gap: 0.5rem;
          margin-top: 0.5rem;
          padding: 0.5rem;
          background-color: var(--bg-primary, #0a0a0a);
          border: 1px solid var(--border-color, #333333);
        }

        .detail-item {
          display: flex;
          gap: 0.25rem;
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.75rem;
        }

        .detail-key {
          color: var(--terminal-amber, #ffb000);
        }

        .detail-value {
          color: var(--text-primary, #e0e0e0);
        }

        .timeline-more {
          text-align: center;
          padding: 0.5rem;
          margin-top: 0.5rem;
          border-top: 1px solid var(--border-color, #333333);
        }

        .empty-state {
          display: flex;
          flex-direction: column;
          align-items: center;
          padding: 2rem;
          text-align: center;
        }

        :global(.empty-hint) {
          margin-top: 0.5rem;
          font-size: 0.8125rem;
        }
      `}</style>
    </TerminalPanel>
  );
}

export default EvolutionTimeline;
