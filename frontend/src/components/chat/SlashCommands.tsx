'use client';

import { useChatStore } from '@/stores/chatStore';
import type { Position } from './PositionsTable';
import type { ConnectionState } from '@/hooks/useWebSocket';

const API_BASE = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8765';

interface SlashCommandResult {
  handled: boolean;
}

interface CommandContext {
  connectionState: ConnectionState;
}

const COMMANDS: Record<string, { description: string; usage: string }> = {
  '/positions': {
    description: 'Show current portfolio positions with P&L',
    usage: '/positions',
  },
  '/status': {
    description: 'Show system health and connection status',
    usage: '/status',
  },
  '/help': {
    description: 'Show available commands',
    usage: '/help',
  },
};

function addSystemMessage(content: string) {
  useChatStore.getState().addMessage({
    id: `cmd-${Date.now()}`,
    role: 'system',
    content,
    messageType: 'text',
    createdAt: Date.now(),
  });
}

function connectionLabel(state: ConnectionState): string {
  switch (state) {
    case 'connected':
      return 'Connected';
    case 'reconnecting':
      return 'Reconnecting...';
    case 'disconnected':
      return 'Disconnected';
  }
}

async function handlePositions(): Promise<void> {
  try {
    const res = await fetch(`${API_BASE}/api/positions`);
    if (!res.ok) {
      addSystemMessage('Failed to fetch positions. Backend may be unavailable.');
      return;
    }
    const data = await res.json();
    const positions: Position[] = Array.isArray(data) ? data : (data.positions ?? []);
    if (positions.length === 0) {
      addSystemMessage('No open positions.');
      return;
    }

    // Format as markdown table for display
    const header = '| Symbol | Qty | Avg Cost | Price | Value | P&L | % |';
    const sep = '|--------|----:|--------:|------:|------:|----:|--:|';
    const rows = positions.map((p) => {
      const pnlSign = p.pnl >= 0 ? '+' : '';
      const pctSign = p.pnlPercent >= 0 ? '+' : '';
      return `| **${p.symbol}** | ${p.quantity} | $${p.avgCost.toFixed(2)} | $${p.currentPrice.toFixed(2)} | $${p.marketValue.toFixed(2)} | ${pnlSign}$${p.pnl.toFixed(2)} | ${pctSign}${p.pnlPercent.toFixed(2)}% |`;
    });

    const totalValue = positions.reduce((s, p) => s + p.marketValue, 0);
    const totalPnL = positions.reduce((s, p) => s + p.pnl, 0);
    const totalSign = totalPnL >= 0 ? '+' : '';

    const table = [
      '**Portfolio Positions**',
      '',
      header,
      sep,
      ...rows,
      '',
      `**Total Value:** $${totalValue.toFixed(2)} | **Total P&L:** ${totalSign}$${totalPnL.toFixed(2)}`,
    ].join('\n');

    addSystemMessage(table);
  } catch {
    addSystemMessage('Failed to fetch positions. Backend may be unavailable.');
  }
}

function handleStatus(ctx: CommandContext): void {
  const lines = [
    '**System Status**',
    '',
    `Backend: ${connectionLabel(ctx.connectionState)}`,
    `Broker: Placeholder — not connected`,
    `Heartbeat: Placeholder — not started`,
    `Last heartbeat: —`,
  ];
  addSystemMessage(lines.join('\n'));
}

function handleHelp(): void {
  const lines = [
    '**Available Commands**',
    '',
    ...Object.entries(COMMANDS).map(
      ([cmd, info]) => `\`${cmd}\` — ${info.description}`,
    ),
    '',
    'Type any other message to chat with Woden.',
  ];
  addSystemMessage(lines.join('\n'));
}

export function isSlashCommand(input: string): boolean {
  return input.startsWith('/');
}

export async function executeSlashCommand(
  input: string,
  ctx: CommandContext,
): Promise<SlashCommandResult> {
  const trimmed = input.trim();
  const cmd = trimmed.split(/\s+/)[0].toLowerCase();

  // Add the user's command as a user message so it shows in the feed
  useChatStore.getState().addMessage({
    id: `user-${Date.now()}`,
    role: 'user',
    content: trimmed,
    messageType: 'text',
    createdAt: Date.now(),
  });

  switch (cmd) {
    case '/positions':
      await handlePositions();
      return { handled: true };
    case '/status':
      handleStatus(ctx);
      return { handled: true };
    case '/help':
      handleHelp();
      return { handled: true };
    default:
      addSystemMessage(`Unknown command: \`${cmd}\`. Type \`/help\` for available commands.`);
      return { handled: true };
  }
}

export { COMMANDS };
export default executeSlashCommand;
