'use client';

import { useCallback } from 'react';
import StatusLine from './StatusLine';
import { BrokerAuthBanner } from '@/components/auth/BrokerAuthBanner';
import { ConversationFeed } from '@/components/chat/ConversationFeed';
import { ChatInput } from '@/components/chat/ChatInput';
import { SettingsPanel } from '@/components/settings/SettingsPanel';
import DashboardGrid from '@/components/dashboard/DashboardGrid';
import { useChat } from '@/hooks/useChat';
import { usePositions } from '@/hooks/usePositions';
import { useFirstRun } from '@/hooks/useFirstRun';
import { useTradeStore } from '@/stores/tradeStore';
import { isSlashCommand, executeSlashCommand } from '@/components/chat/SlashCommands';

export default function HomeClient() {
  const { connectionState, sendMessage, sendApproval, sendStop } = useChat();
  const updateProposal = useTradeStore((s) => s.updateProposal);
  const { summary } = usePositions();
  useFirstRun(sendMessage);

  const handleTradeApprove = useCallback(
    (id: string) => {
      updateProposal(id, { status: 'approved' });
      sendApproval(id, true);
    },
    [updateProposal, sendApproval],
  );

  const handleTradeReject = useCallback(
    (id: string, reason?: string) => {
      updateProposal(id, { status: 'rejected' });
      sendApproval(id, false, reason);
    },
    [updateProposal, sendApproval],
  );

  const handleSend = useCallback(
    (content: string) => {
      if (isSlashCommand(content)) {
        executeSlashCommand(content, { connectionState });
        return;
      }
      sendMessage(content);
    },
    [connectionState, sendMessage],
  );

  return (
    <div className="flex h-screen flex-col bg-woden-bg">
      <StatusLine
          connectionState={connectionState}
          accountValue={summary ? parseFloat(summary.total_market_value) : null}
          dailyPnL={summary ? parseFloat(summary.total_unrealized_pnl) : null}
        />
      <BrokerAuthBanner />
      <div className="flex flex-1 min-h-0 flex-col lg:flex-row">
        {/* Left: Chat (1/3) */}
        <div className="flex w-full lg:w-1/3 flex-col border-r border-woden-border">
          <ConversationFeed onTradeApprove={handleTradeApprove} onTradeReject={handleTradeReject} />
          <ChatInput onSend={handleSend} onStop={sendStop} />
        </div>
        {/* Right: Dashboard (2/3) */}
        <DashboardGrid />
      </div>
      <SettingsPanel />
    </div>
  );
}
