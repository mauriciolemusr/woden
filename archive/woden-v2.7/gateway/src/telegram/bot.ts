/**
 * Telegram Bot for Woden Trading Assistant
 *
 * Handles Telegram integration with:
 * - User allowlisting
 * - Message sending/receiving
 * - Inline keyboard for trade confirmations
 * - Command handling (/status, /positions, etc.)
 */

import { Telegraf, Context, Markup } from 'telegraf';
import { Message, Update } from 'telegraf/types';
import { logger } from '../index.js';
import { WebSocketServer } from '../server.js';
import {
  Platform,
  createInboundMessage,
  parseConfirmationResponse,
  OutboundMessage
} from '../types/messages.js';

// Callback data prefix
const CONFIRM_PREFIX = 'confirm:';
const REJECT_PREFIX = 'reject:';
const SCHEDULE_APPROVE_PREFIX = 'sched_approve:';
const SCHEDULE_REJECT_PREFIX = 'sched_reject:';

export class TelegramBot {
  private bot: Telegraf;
  private token: string;
  private allowedUsers: Set<string>;
  private wsServer: WebSocketServer;
  private isShuttingDown: boolean = false;
  private launchPromise: Promise<void> | null = null;
  private pendingProposals: Map<string, {
    proposalId: string;
    chatId: number;
    messageId?: number;
  }> = new Map();
  private pendingSchedules: Map<string, { jobId: string; chatId: number; messageId?: number }> = new Map();

  constructor(token: string, allowedUsers: string[], wsServer: WebSocketServer) {
    this.token = token;
    this.allowedUsers = new Set(allowedUsers);
    this.wsServer = wsServer;

    // Create Telegraf bot
    this.bot = new Telegraf(token);

    // Register with WebSocket server
    this.wsServer.registerPlatform('telegram', 'disconnected');
    this.wsServer.registerOutboundHandler('telegram', this.handleOutboundMessage.bind(this));

    this.setupMiddleware();
    this.setupHandlers();
  }

  /**
   * Set up middleware for user verification
   */
  private setupMiddleware(): void {
    // User allowlist middleware
    this.bot.use(async (ctx, next) => {
      const userId = ctx.from?.id?.toString();

      if (!userId) {
        logger.debug('Telegram message without user ID ignored');
        return;
      }

      if (!this.isAllowedUser(userId)) {
        logger.debug('Telegram message from non-allowed user ignored', { userId });
        return;
      }

      return next();
    });
  }

  /**
   * Set up command and message handlers
   */
  private setupHandlers(): void {
    // Start command
    this.bot.start(async (ctx) => {
      await ctx.reply(
        'Welcome to Woden Trading Assistant!\n\n' +
        'You will receive trade proposals here. Reply to confirm or reject.\n\n' +
        'Commands:\n' +
        '/status - Check system status\n' +
        '/stop - Cancel running agent\n' +
        '/help - Show help message'
      );
    });

    // Status command
    this.bot.command('status', async (ctx) => {
      const backendConnected = this.wsServer.isBackendConnected();
      const status = backendConnected ? 'CONNECTED' : 'DISCONNECTED';
      await ctx.reply(
        `Woden Trading Assistant\n\n` +
        `Backend: ${status}\n` +
        `Telegram: CONNECTED`
      );
    });

    // Help command
    this.bot.command('help', async (ctx) => {
      await ctx.reply(
        'Woden Trading Assistant\n\n' +
        'How to use:\n' +
        '- You will receive trade proposals\n' +
        '- Click CONFIRM or REJECT button\n' +
        '- Or reply with "yes" or "no"\n\n' +
        'Commands:\n' +
        '/status - System status\n' +
        '/stop - Cancel running agent\n' +
        '/help - This message'
      );
    });

    // Stop command — cancel any running agent task
    this.bot.command('stop', async (ctx) => {
      this.wsServer.sendStopSignal();
      await ctx.reply('Stop signal sent — Woden will halt at the next checkpoint.');
    });

    // Callback query handler (for inline buttons)
    this.bot.on('callback_query', async (ctx) => {
      await this.handleCallbackQuery(ctx);
    });

    // Text message handler
    this.bot.on('text', async (ctx) => {
      await this.handleTextMessage(ctx);
    });

    // Error handler
    this.bot.catch((error, ctx) => {
      logger.error('Telegram bot error', {
        error: error instanceof Error ? error.message : String(error),
        updateType: ctx.updateType
      });
    });
  }

  /**
   * Check if user is allowed
   */
  private isAllowedUser(userId: string): boolean {
    if (this.allowedUsers.size === 0) {
      return true; // Allow all if no users specified
    }
    return this.allowedUsers.has(userId);
  }

  /**
   * Handle text messages
   */
  private async handleTextMessage(ctx: Context<Update.MessageUpdate>): Promise<void> {
    const message = ctx.message as Message.TextMessage;
    if (!message?.text) return;

    const content = message.text.trim();
    const userId = ctx.from?.id?.toString();
    const chatId = message.chat.id;

    if (!userId) return;

    logger.info('Telegram message received', {
      userId,
      chatId,
      contentPreview: content.substring(0, 50)
    });

    // Check for confirmation response — only if there's a pending proposal for this chat
    const hasPending = Array.from(this.pendingProposals.values()).some(p => p.chatId === chatId);
    const confirmResponse = parseConfirmationResponse(content);
    if (confirmResponse.isConfirmation && hasPending) {
      this.handleConfirmationResponse(
        chatId,
        userId,
        confirmResponse.confirmed,
        confirmResponse.modifiedQuantity
      );

      // Send acknowledgment
      const ackMessage = confirmResponse.confirmed
        ? 'Trade confirmed'
        : 'Trade rejected';
      await ctx.reply(ackMessage);
      return;
    }

    // Create and send inbound message
    const inboundMessage = createInboundMessage(
      'telegram',
      userId,
      chatId.toString(),
      content,
      {
        senderName: this.formatUserName(ctx.from),
        metadata: {
          messageId: message.message_id,
          chatType: message.chat.type
        }
      }
    );

    this.wsServer.sendInboundMessage(inboundMessage);
  }

  /**
   * Handle callback query from inline buttons
   */
  private async handleCallbackQuery(ctx: Context<Update.CallbackQueryUpdate>): Promise<void> {
    const callbackQuery = ctx.callbackQuery;
    if (!('data' in callbackQuery)) return;

    const data = callbackQuery.data;
    const userId = callbackQuery.from.id.toString();

    if (!this.isAllowedUser(userId)) {
      await ctx.answerCbQuery('You are not authorized');
      return;
    }

    let proposalId: string | undefined;
    let confirmed: boolean | undefined;

    if (data.startsWith(CONFIRM_PREFIX)) {
      proposalId = data.substring(CONFIRM_PREFIX.length);
      confirmed = true;
    } else if (data.startsWith(REJECT_PREFIX)) {
      proposalId = data.substring(REJECT_PREFIX.length);
      confirmed = false;
    }

    // Handle schedule approval buttons
    let schedJobId: string | undefined;
    let schedConfirmed: boolean | undefined;

    if (data.startsWith(SCHEDULE_APPROVE_PREFIX)) {
      schedJobId = data.substring(SCHEDULE_APPROVE_PREFIX.length);
      schedConfirmed = true;
    } else if (data.startsWith(SCHEDULE_REJECT_PREFIX)) {
      schedJobId = data.substring(SCHEDULE_REJECT_PREFIX.length);
      schedConfirmed = false;
    }

    if (schedJobId !== undefined && schedConfirmed !== undefined) {
      logger.info('Telegram schedule button pressed', { schedJobId, schedConfirmed, userId });

      // Route as inbound message — main.py will dispatch to ConfirmationRouter
      this.wsServer.sendInboundMessage(createInboundMessage(
        'telegram',
        userId,
        callbackQuery.from.id.toString(),
        schedConfirmed ? 'yes' : 'no',
        { senderName: this.formatUserName(callbackQuery.from) }
      ));

      const resultText = schedConfirmed ? '✅ Schedule approved' : '❌ Schedule rejected';
      try {
        await ctx.editMessageText(resultText);
      } catch (error) {
        logger.debug('Could not edit schedule proposal message', { error });
      }

      await ctx.answerCbQuery(schedConfirmed ? 'Approved' : 'Rejected');
      this.pendingSchedules.delete(schedJobId);
      return;
    }

    if (proposalId !== undefined && confirmed !== undefined) {
      logger.info('Telegram button confirmation received', {
        proposalId,
        confirmed,
        userId
      });

      // Send confirmation to backend
      this.wsServer.sendConfirmationResponse(
        proposalId,
        confirmed,
        userId,
        'telegram'
      );

      // Update the message
      const resultText = confirmed ? 'CONFIRMED' : 'REJECTED';
      try {
        await ctx.editMessageText(
          `Trade ${proposalId} ${resultText} by ${this.formatUserName(callbackQuery.from)}`
        );
      } catch (error) {
        // Message may already be edited
        logger.debug('Could not edit Telegram message', { error });
      }

      await ctx.answerCbQuery(`Trade ${resultText}`);

      // Remove from pending
      this.pendingProposals.delete(proposalId);
    }
  }

  /**
   * Handle text-based confirmation response
   */
  private handleConfirmationResponse(
    chatId: number,
    userId: string,
    confirmed: boolean,
    modifiedQuantity?: number
  ): void {
    // Find pending proposal for this chat
    const proposals = Array.from(this.pendingProposals.entries());
    const latestProposal = proposals.find(([_, p]) => p.chatId === chatId);

    if (latestProposal) {
      const [proposalKey, proposal] = latestProposal;

      logger.info('Telegram text confirmation received', {
        proposalId: proposal.proposalId,
        confirmed,
        modifiedQuantity
      });

      this.wsServer.sendConfirmationResponse(
        proposal.proposalId,
        confirmed,
        userId,
        'telegram',
        modifiedQuantity
      );

      this.pendingProposals.delete(proposalKey);
    } else {
      logger.warn('Confirmation received but no pending proposals for this chat', { chatId });
    }
  }

  /**
   * Format user name for display
   */
  private formatUserName(user: {
    first_name?: string;
    last_name?: string;
    username?: string;
  } | undefined): string {
    if (!user) return 'Unknown';
    if (user.username) return `@${user.username}`;
    if (user.first_name) {
      return user.last_name
        ? `${user.first_name} ${user.last_name}`
        : user.first_name;
    }
    return 'Unknown';
  }

  /**
   * Handle outbound message from backend
   */
  private handleOutboundMessage(message: OutboundMessage): void {
    const chatId = parseInt(message.chatId, 10);
    if (isNaN(chatId)) {
      logger.error('Invalid Telegram chat ID', { chatId: message.chatId });
      return;
    }

    // Check if this is a schedule proposal
    const isSchedule = message.content.includes('Woden wants to schedule');
    let schedJobId: string | undefined;

    if (isSchedule) {
      const jobMatch = message.content.match(/job:([a-f0-9]+)/);
      if (jobMatch) {
        schedJobId = jobMatch[1];
        this.pendingSchedules.set(schedJobId, { jobId: schedJobId, chatId });
      }
    }

    // Check if this is a trade proposal notification
    const isProposal = message.content.includes('TRADE PROPOSAL');
    let proposalId: string | undefined;

    if (isProposal) {
      const proposalMatch = message.content.match(/\[([^\]]+)\]/);
      if (proposalMatch) {
        proposalId = proposalMatch[1];
        this.pendingProposals.set(proposalId, {
          proposalId,
          chatId
        });
      }
    }

    // Send message with appropriate buttons
    if (isSchedule && schedJobId) {
      this.sendScheduleProposalMessage(chatId, message.content, schedJobId).catch((error) => {
        logger.error('Schedule proposal buttons failed, falling back to plain text', { error });
        this.sendMessage(chatId, message.content).catch((err) => {
          logger.error('Fallback message also failed', { err });
        });
      });
    } else if (isProposal && proposalId) {
      this.sendProposalMessage(chatId, message.content, proposalId).catch((error) => {
        logger.error('Failed to send Telegram proposal message', { error });
      });
    } else {
      this.sendMessage(chatId, message.content).catch((error) => {
        logger.error('Failed to send Telegram message', { error });
      });
    }
  }

  /**
   * Send a proposal message with confirmation buttons
   */
  async sendProposalMessage(chatId: number, content: string, proposalId: string): Promise<void> {
    try {
      // Create inline keyboard with confirm/reject buttons
      const keyboard = Markup.inlineKeyboard([
        Markup.button.callback('CONFIRM', `${CONFIRM_PREFIX}${proposalId}`),
        Markup.button.callback('REJECT', `${REJECT_PREFIX}${proposalId}`)
      ]);

      const sentMessage = await this.bot.telegram.sendMessage(
        chatId,
        content,
        keyboard
      );

      // Track proposal (create entry if not already set by handleOutboundMessage)
      let proposal = this.pendingProposals.get(proposalId);
      if (!proposal) {
        proposal = { proposalId, chatId };
        this.pendingProposals.set(proposalId, proposal);
      }
      proposal.messageId = sentMessage.message_id;

      logger.debug('Telegram proposal message sent', {
        chatId,
        proposalId,
        messageId: sentMessage.message_id
      });

    } catch (error) {
      logger.error('Failed to send Telegram proposal message', { error, chatId });
      throw error;
    }
  }

  /**
   * Send a schedule proposal message with APPROVE/REJECT buttons
   */
  async sendScheduleProposalMessage(chatId: number, content: string, jobId: string): Promise<void> {
    try {
      const keyboard = Markup.inlineKeyboard([
        Markup.button.callback('✅ APPROVE', `${SCHEDULE_APPROVE_PREFIX}${jobId}`),
        Markup.button.callback('❌ REJECT', `${SCHEDULE_REJECT_PREFIX}${jobId}`)
      ]);

      const sentMessage = await this.bot.telegram.sendMessage(chatId, content, keyboard);

      const pending = this.pendingSchedules.get(jobId);
      if (pending) pending.messageId = sentMessage.message_id;

      logger.debug('Schedule proposal message sent', { chatId, jobId });
    } catch (error) {
      logger.error('Failed to send schedule proposal message', { error, chatId });
      throw error;
    }
  }

  /**
   * Send a regular message
   */
  async sendMessage(chatId: number, content: string): Promise<void> {
    try {
      await this.bot.telegram.sendMessage(chatId, content);
      logger.debug('Telegram message sent', { chatId });
    } catch (error) {
      logger.error('Failed to send Telegram message', { error, chatId });
      throw error;
    }
  }

  /**
   * Start the bot
   */
  async start(): Promise<void> {
    if (!this.token) {
      throw new Error('Telegram token not provided');
    }

    this.wsServer.updatePlatformStatus('telegram', 'connecting');

    // Verify token is valid before launching polling loop
    await this.bot.telegram.getMe();

    // bot.launch() runs the long-polling loop and never resolves until bot.stop()
    // is called — do NOT await it. Fire and forget; attach error handler.
    this.launchPromise = this.bot.launch({ dropPendingUpdates: true });
    this.launchPromise.catch((error) => {
      if (!this.isShuttingDown) {
        logger.error('Telegram polling error', { error });
        this.wsServer.updatePlatformStatus('telegram', 'error', 'Polling failed');
      }
    });

    logger.info('Telegram bot started');
    this.wsServer.updatePlatformStatus('telegram', 'connected');
  }

  /**
   * Add user to allowlist
   */
  addAllowedUser(userId: string): void {
    this.allowedUsers.add(userId);
    logger.info('Added Telegram allowed user', { userId });
  }

  /**
   * Remove user from allowlist
   */
  removeAllowedUser(userId: string): void {
    this.allowedUsers.delete(userId);
    logger.info('Removed Telegram allowed user', { userId });
  }

  /**
   * Check if bot is running
   */
  isRunning(): boolean {
    // Telegraf doesn't have a direct "isRunning" check, but we can check
    // if the bot has been launched by checking internal state
    return !this.isShuttingDown && this.bot !== null;
  }

  /**
   * Get bot info
   */
  async getBotInfo(): Promise<{ username: string; id: number } | null> {
    try {
      const me = await this.bot.telegram.getMe();
      return {
        username: me.username || 'unknown',
        id: me.id
      };
    } catch {
      return null;
    }
  }

  /**
   * Stop the bot
   */
  async stop(): Promise<void> {
    this.isShuttingDown = true;
    this.wsServer.updatePlatformStatus('telegram', 'disconnected');

    try {
      this.bot.stop('Shutdown requested');
      logger.info('Telegram bot stopped');
    } catch (error) {
      logger.error('Error stopping Telegram bot', { error });
    }
  }
}
