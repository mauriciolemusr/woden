'use client';

import React, { useState, useEffect, useCallback } from 'react';
import { TerminalFrame } from '@/components/layout/TerminalFrame';
import { Header } from '@/components/layout/Header';
import { Navigation } from '@/components/layout/Navigation';
import { StatusBar } from '@/components/layout/StatusBar';
import { TerminalPanel } from '@/components/shared/TerminalPanel';
import { TerminalText } from '@/components/shared/TerminalText';
import { ProposalCard } from '@/components/proposals/ProposalCard';
import { ProposalDetail } from '@/components/proposals/ProposalDetail';
import { useProposalStore } from '@/stores/proposalStore';
import { useWebSocket } from '@/hooks/useWebSocket';
import { useKeyboardNavContext } from '@/hooks/KeyboardNavProvider';
import type { Proposal } from '@/types/trading';
import type { WSMessage } from '@/types/websocket';

/**
 * ProposalsPage - Main proposals view
 * Displays list of pending proposals with ability to confirm/reject
 * Keyboard: j/k to navigate, y to confirm, n to reject, Enter for details
 */
export default function ProposalsPage() {
  const { proposals, selectedProposalId, selectProposal, updateProposal, getProposalsArray } = useProposalStore();
  const [showDetail, setShowDetail] = useState(false);
  const [filter, setFilter] = useState<'all' | 'active' | 'expired'>('active');

  const { send, isConnected } = useWebSocket({
    onMessage: handleWebSocketMessage,
  });

  const { state, setMaxIndex, registerHandlers, unregisterHandlers } = useKeyboardNavContext();

  // Get proposals array from Map
  const proposalsArray = getProposalsArray();

  // Filter proposals based on selected filter
  const filteredProposals = proposalsArray.filter((p) => {
    switch (filter) {
      case 'active':
        return p.status === 'PROPOSED' || p.status === 'PENDING_CONFIRMATION';
      case 'expired':
        return p.status === 'EXPIRED' || p.status === 'REJECTED';
      case 'all':
      default:
        return true;
    }
  });

  const selectedProposal = proposals.get(selectedProposalId || '');
  const activeProposals = proposalsArray.filter(
    (p) => p.status === 'PROPOSED' || p.status === 'PENDING_CONFIRMATION'
  );

  // Handle WebSocket messages
  function handleWebSocketMessage(message: WSMessage) {
    switch (message.type) {
      case 'proposal.expiring':
        // Update countdown for specific proposal
        updateProposal(message.data.id, {
          remainingSeconds: message.data.remainingSeconds,
        });
        break;
      // Handle other proposal-related messages
    }
  }

  // Confirm proposal action
  const handleConfirm = useCallback((proposal?: Proposal) => {
    const target = proposal || selectedProposal;
    if (!target || !isConnected) return;

    send({
      type: 'confirm_proposal',
      proposalId: target.id,
    });

    updateProposal(target.id, { status: 'PENDING_CONFIRMATION' });
  }, [selectedProposal, isConnected, send, updateProposal]);

  // Reject proposal action
  const handleReject = useCallback((proposal?: Proposal) => {
    const target = proposal || selectedProposal;
    if (!target || !isConnected) return;

    send({
      type: 'reject_proposal',
      proposalId: target.id,
      reason: 'User rejected',
    });

    updateProposal(target.id, { status: 'REJECTED' });
  }, [selectedProposal, isConnected, send, updateProposal]);

  // Handle selection change from keyboard navigation
  const handleSelect = useCallback((index: number) => {
    if (filteredProposals[index]) {
      selectProposal(filteredProposals[index].id);
    }
  }, [filteredProposals, selectProposal]);

  // Open detail view
  const handleOpenDetail = useCallback(() => {
    if (selectedProposal) {
      setShowDetail(true);
    }
  }, [selectedProposal]);

  // Close detail view
  const handleCloseDetail = useCallback(() => {
    setShowDetail(false);
  }, []);

  // Register keyboard handlers
  useEffect(() => {
    setMaxIndex(filteredProposals.length);

    registerHandlers({
      onConfirm: () => handleConfirm(),
      onReject: () => handleReject(),
      onSelect: (index) => {
        if (typeof index === 'number') {
          handleSelect(index);
        } else {
          handleOpenDetail();
        }
      },
      onEscape: handleCloseDetail,
    });

    return () => unregisterHandlers();
  }, [
    filteredProposals.length,
    setMaxIndex,
    registerHandlers,
    unregisterHandlers,
    handleConfirm,
    handleReject,
    handleSelect,
    handleOpenDetail,
    handleCloseDetail,
  ]);

  // Update selection when navigating
  useEffect(() => {
    if (filteredProposals[state.selectedIndex]) {
      selectProposal(filteredProposals[state.selectedIndex].id);
    }
  }, [state.selectedIndex, filteredProposals, selectProposal]);

  return (
    <TerminalFrame>
      <Header />
      <Navigation />

      <div className="proposals-page">
        <div className="proposals-content">
          {/* Proposals List */}
          <div className="proposals-list-section">
            <TerminalPanel
              title={`PROPOSALS (${activeProposals.length} active)`}
              headerActions={
                <div className="filter-buttons">
                  <button
                    className={`filter-btn ${filter === 'active' ? 'active' : ''}`}
                    onClick={() => setFilter('active')}
                  >
                    Active
                  </button>
                  <button
                    className={`filter-btn ${filter === 'all' ? 'active' : ''}`}
                    onClick={() => setFilter('all')}
                  >
                    All
                  </button>
                  <button
                    className={`filter-btn ${filter === 'expired' ? 'active' : ''}`}
                    onClick={() => setFilter('expired')}
                  >
                    Expired
                  </button>
                </div>
              }
            >
              <div className="proposals-list">
                {filteredProposals.length === 0 ? (
                  <div className="empty-state">
                    <TerminalText dim>No proposals to display</TerminalText>
                    <TerminalText dim className="empty-hint">
                      Proposals will appear here when Woden identifies trading opportunities
                    </TerminalText>
                  </div>
                ) : (
                  filteredProposals.map((proposal, index) => (
                    <ProposalCard
                      key={proposal.id}
                      proposal={proposal}
                      isSelected={selectedProposalId === proposal.id}
                      onSelect={(p) => selectProposal(p.id)}
                      onConfirm={() => handleConfirm(proposal)}
                      onReject={() => handleReject(proposal)}
                    />
                  ))
                )}
              </div>
            </TerminalPanel>
          </div>

          {/* Detail Panel */}
          <div className="proposals-detail-section">
            {selectedProposal ? (
              <ProposalDetail
                proposal={selectedProposal}
                onConfirm={() => handleConfirm()}
                onReject={() => handleReject()}
                onClose={handleCloseDetail}
              />
            ) : (
              <div className="no-selection">
                <TerminalText dim>Select a proposal to view details</TerminalText>
                <TerminalText dim className="keyboard-hint">
                  Use <kbd>j</kbd>/<kbd>k</kbd> to navigate, <kbd>Enter</kbd> to view
                </TerminalText>
              </div>
            )}
          </div>
        </div>

        {/* Keyboard hints */}
        <div className="keyboard-bar">
          <span className="key-hint">
            <kbd>j</kbd>/<kbd>k</kbd> Navigate
          </span>
          <span className="key-hint">
            <kbd>y</kbd> Confirm
          </span>
          <span className="key-hint">
            <kbd>n</kbd> Reject
          </span>
          <span className="key-hint">
            <kbd>Enter</kbd> Details
          </span>
          <span className="key-hint">
            <kbd>?</kbd> Help
          </span>
        </div>
      </div>

      <StatusBar />

      <style jsx>{`
        .proposals-page {
          flex: 1;
          display: flex;
          flex-direction: column;
          overflow: hidden;
        }

        .proposals-content {
          flex: 1;
          display: grid;
          grid-template-columns: 1fr 1fr;
          gap: 1rem;
          padding: 1rem;
          overflow: hidden;
        }

        .proposals-list-section {
          display: flex;
          flex-direction: column;
          overflow: hidden;
        }

        .proposals-list-section :global(.terminal-panel) {
          display: flex;
          flex-direction: column;
          flex: 1;
          overflow: hidden;
        }

        .proposals-list-section :global(.terminal-panel-content) {
          flex: 1;
          overflow: auto;
        }

        .proposals-list {
          display: flex;
          flex-direction: column;
          gap: 0.75rem;
        }

        .proposals-detail-section {
          display: flex;
          flex-direction: column;
          overflow: auto;
        }

        .filter-buttons {
          display: flex;
          gap: 0.25rem;
        }

        .filter-btn {
          padding: 0.25rem 0.5rem;
          background: transparent;
          border: 1px solid var(--border-color, #333333);
          color: var(--text-dim, #666666);
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.6875rem;
          text-transform: uppercase;
          cursor: pointer;
          transition: all 0.15s ease;
        }

        .filter-btn:hover {
          border-color: var(--terminal-green-dim, #00cc33);
          color: var(--text-primary, #e0e0e0);
        }

        .filter-btn.active {
          border-color: var(--terminal-green, #00ff41);
          color: var(--terminal-green, #00ff41);
          background-color: rgba(0, 255, 65, 0.1);
        }

        .empty-state {
          display: flex;
          flex-direction: column;
          align-items: center;
          justify-content: center;
          padding: 3rem 1rem;
          text-align: center;
        }

        :global(.empty-hint) {
          margin-top: 0.5rem;
          font-size: 0.8125rem;
        }

        .no-selection {
          display: flex;
          flex-direction: column;
          align-items: center;
          justify-content: center;
          height: 100%;
          text-align: center;
          padding: 2rem;
          background-color: var(--bg-secondary, #111111);
          border: 1px solid var(--border-color, #333333);
        }

        :global(.keyboard-hint) {
          margin-top: 0.75rem;
          font-size: 0.8125rem;
        }

        :global(.keyboard-hint kbd),
        .key-hint kbd {
          display: inline-block;
          padding: 0.125rem 0.375rem;
          font-size: 0.75rem;
          background-color: var(--bg-secondary, #111111);
          border: 1px solid var(--border-color, #333333);
          border-radius: 2px;
          color: var(--terminal-green, #00ff41);
        }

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
      `}</style>
    </TerminalFrame>
  );
}
