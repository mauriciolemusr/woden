'use client';

import React, { useEffect, useState } from 'react';
import { useProposalStore } from '@/stores/proposalStore';
import { TerminalPanel } from '@/components/shared/TerminalPanel';
import { TerminalText } from '@/components/shared/TerminalText';
import type { Proposal } from '@/types/trading';

/**
 * ProposalCard - Individual proposal display with countdown timer
 */
function ProposalCard({ proposal }: { proposal: Proposal }) {
  const [remainingTime, setRemainingTime] = useState(proposal.remainingSeconds);

  useEffect(() => {
    const timer = setInterval(() => {
      setRemainingTime((prev) => Math.max(0, prev - 1));
    }, 1000);
    return () => clearInterval(timer);
  }, []);

  const formatTime = (seconds: number) => {
    const mins = Math.floor(seconds / 60);
    const secs = seconds % 60;
    return `${mins}:${secs.toString().padStart(2, '0')}`;
  };

  const getTimeVariant = () => {
    if (remainingTime < 60) return 'loss';
    if (remainingTime < 180) return 'warning';
    return 'amber';
  };

  const getSideClass = () => {
    return proposal.side === 'BUY' ? 'proposal-buy' : 'proposal-sell';
  };

  return (
    <div className={`proposal-card ${getSideClass()}`}>
      <div className="proposal-header">
        <TerminalText variant={proposal.side === 'BUY' ? 'green' : 'loss'} bold>
          {proposal.side} {proposal.symbol} {proposal.quantity} @ ${proposal.limitPrice?.toFixed(2) || 'MKT'}
        </TerminalText>
      </div>
      <div className="proposal-details">
        <div className="proposal-stat">
          <TerminalText dim>Confidence:</TerminalText>
          <TerminalText variant="amber">{Math.round(proposal.confidence * 100)}%</TerminalText>
        </div>
        <div className="proposal-stat">
          <TerminalText variant={getTimeVariant()}>{formatTime(remainingTime)} rem</TerminalText>
        </div>
      </div>
      <div className="proposal-actions">
        <TerminalText dim>[Y]Confirm [N]Reject</TerminalText>
      </div>
      <style jsx>{`
        .proposal-card {
          border: 1px solid var(--border-color, #333333);
          padding: 0.75rem;
          margin-bottom: 0.5rem;
          border-left: 3px solid var(--terminal-green, #00ff41);
        }
        .proposal-card.proposal-sell {
          border-left-color: var(--color-loss, #ff3333);
        }
        .proposal-header {
          margin-bottom: 0.5rem;
        }
        .proposal-details {
          display: flex;
          justify-content: space-between;
          align-items: center;
          margin-bottom: 0.5rem;
          font-size: 0.85rem;
        }
        .proposal-stat {
          display: flex;
          gap: 0.5rem;
          align-items: center;
        }
        .proposal-actions {
          font-size: 0.75rem;
        }
      `}</style>
    </div>
  );
}

/**
 * ActiveProposals - Widget showing pending trade proposals
 */
export function ActiveProposals() {
  const getProposalsArray = useProposalStore((state) => state.getProposalsArray);
  const proposals = getProposalsArray();
  const activeProposals = proposals.filter(
    (p) => p.status === 'PROPOSED' || p.status === 'PENDING_CONFIRMATION'
  );

  const title = `ACTIVE PROPOSALS (${activeProposals.length})`;

  return (
    <TerminalPanel title={title}>
      <div className="proposals-container">
        {activeProposals.length === 0 ? (
          <div className="no-proposals">
            <TerminalText dim>No active proposals</TerminalText>
          </div>
        ) : (
          activeProposals.map((proposal) => (
            <ProposalCard key={proposal.id} proposal={proposal} />
          ))
        )}
      </div>
      <style jsx>{`
        .proposals-container {
          max-height: 200px;
          overflow-y: auto;
        }
        .no-proposals {
          text-align: center;
          padding: 1rem;
        }
      `}</style>
    </TerminalPanel>
  );
}

export default ActiveProposals;
