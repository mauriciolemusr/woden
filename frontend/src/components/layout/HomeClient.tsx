'use client';

import { useCallback } from 'react';
import StatusLine from './StatusLine';
import { ConversationFeed } from '@/components/chat/ConversationFeed';
import { ChatInput } from '@/components/chat/ChatInput';
import { useChat } from '@/hooks/useChat';
import { useFirstRun } from '@/hooks/useFirstRun';
import { isSlashCommand, executeSlashCommand } from '@/components/chat/SlashCommands';

export default function HomeClient() {
  const { connectionState, sendMessage } = useChat();
  useFirstRun(sendMessage);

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
      <ConversationFeed />
      <ChatInput onSend={handleSend} />
    </div>
  );
}
