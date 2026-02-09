'use client';

import { useCallback } from 'react';
import StatusLine from './StatusLine';
import { BrokerAuthBanner } from '@/components/auth/BrokerAuthBanner';
import { ConversationFeed } from '@/components/chat/ConversationFeed';
import { ChatInput } from '@/components/chat/ChatInput';
import { SettingsPanel } from '@/components/settings/SettingsPanel';
import { useChat } from '@/hooks/useChat';
import { useFirstRun } from '@/hooks/useFirstRun';
import { useTradeStore } from '@/stores/tradeStore';
import { isSlashCommand, executeSlashCommand } from '@/components/chat/SlashCommands';

export default function HomeClient() {
  const { connectionState, sendMessage, sendApproval } = useChat();
  const updateProposal = useTradeStore((s) => s.updateProposal);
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
      <StatusLine connectionState={connectionState} />
      <BrokerAuthBanner />
      <ConversationFeed onTradeApprove={handleTradeApprove} onTradeReject={handleTradeReject} />
      <ChatInput onSend={handleSend} />
      <SettingsPanel />
    </div>
  );
}
