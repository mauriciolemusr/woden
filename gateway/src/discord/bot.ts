/**
 * Discord Bot for Woden Trading Assistant
 *
 * Handles Discord integration with:
 * - Channel and user allowlisting
 * - Message sending/receiving
 * - Slash commands for trading operations
 * - Confirmation handling via reactions and buttons
 */

import {
  Client,
  GatewayIntentBits,
  Events,
  Message,
  TextChannel,
  DMChannel,
  ChannelType,
  ActionRowBuilder,
  ButtonBuilder,
  ButtonStyle,
  ButtonInteraction,
  ComponentType,
  Partials
} from 'discord.js';
import { logger } from '../index.js';
import { WebSocketServer } from '../server.js';
import {
  Platform,
  createInboundMessage,
  parseConfirmationResponse,
  OutboundMessage
} from '../types/messages.js';

// Button timeout for trade confirmations (10 minutes)
const BUTTON_TIMEOUT_MS = 600000;

export class DiscordBot {
  private client: Client;
  private token: string;
  private allowedChannels: Set<string>;
  private allowedUsers: Set<string>;
  private wsServer: WebSocketServer;
  private isShuttingDown: boolean = false;
  private pendingProposals: Map<string, {
    proposalId: string;
    channelId: string;
    messageId?: string;
  }> = new Map();

  constructor(
    token: string,
    allowedChannels: string[],
    allowedUsers: string[],
    wsServer: WebSocketServer
  ) {
    this.token = token;
    this.allowedChannels = new Set(allowedChannels);
    this.allowedUsers = new Set(allowedUsers);
    this.wsServer = wsServer;

    // Create Discord client with required intents
    this.client = new Client({
      intents: [
        GatewayIntentBits.Guilds,
        GatewayIntentBits.GuildMessages,
        GatewayIntentBits.MessageContent,
        GatewayIntentBits.DirectMessages,
        GatewayIntentBits.DirectMessageReactions
      ],
      partials: [
        Partials.Channel,
        Partials.Message
      ]
    });

    // Register with WebSocket server
    this.wsServer.registerPlatform('discord', 'disconnected');
    this.wsServer.registerOutboundHandler('discord', this.handleOutboundMessage.bind(this));

    this.setupEventHandlers();
  }

  /**
   * Set up Discord event handlers
   */
  private setupEventHandlers(): void {
    // Ready event
    this.client.once(Events.ClientReady, (client) => {
      logger.info('Discord bot connected', {
        username: client.user.tag,
        guilds: client.guilds.cache.size
      });
      this.wsServer.updatePlatformStatus('discord', 'connected');
    });

    // Message event
    this.client.on(Events.MessageCreate, (message) => {
      this.handleMessage(message);
    });

    // Button interaction
    this.client.on(Events.InteractionCreate, async (interaction) => {
      if (interaction.isButton()) {
        await this.handleButtonInteraction(interaction);
      }
    });

    // Error handling
    this.client.on(Events.Error, (error) => {
      logger.error('Discord client error', { error: error.message });
      this.wsServer.updatePlatformStatus('discord', 'error', error.message);
    });

    // Disconnect event
    this.client.on(Events.ShardDisconnect, () => {
      if (!this.isShuttingDown) {
        logger.warn('Discord bot disconnected');
        this.wsServer.updatePlatformStatus('discord', 'disconnected');
      }
    });

    // Reconnect event
    this.client.on(Events.ShardReconnecting, () => {
      logger.info('Discord bot reconnecting');
      this.wsServer.updatePlatformStatus('discord', 'connecting');
    });

    // Resume event
    this.client.on(Events.ShardResume, () => {
      logger.info('Discord bot resumed');
      this.wsServer.updatePlatformStatus('discord', 'connected');
    });
  }

  /**
   * Connect to Discord
   */
  async connect(): Promise<void> {
    if (!this.token) {
      throw new Error('Discord token not provided');
    }

    this.wsServer.updatePlatformStatus('discord', 'connecting');

    try {
      await this.client.login(this.token);
    } catch (error) {
      logger.error('Failed to connect to Discord', { error });
      this.wsServer.updatePlatformStatus('discord', 'error', 'Login failed');
      throw error;
    }
  }

  /**
   * Check if channel is allowed
   */
  private isAllowedChannel(channelId: string): boolean {
    if (this.allowedChannels.size === 0) {
      return true; // Allow all if no channels specified
    }
    return this.allowedChannels.has(channelId);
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
   * Handle incoming message
   */
  private handleMessage(message: Message): void {
    // Ignore bot messages
    if (message.author.bot) return;

    // Check user allowlist
    if (!this.isAllowedUser(message.author.id)) {
      logger.debug('Discord message from non-allowed user ignored', {
        userId: message.author.id
      });
      return;
    }

    // Check channel allowlist (for guild messages)
    if (message.channel.type === ChannelType.GuildText) {
      if (!this.isAllowedChannel(message.channel.id)) {
        logger.debug('Discord message from non-allowed channel ignored', {
          channelId: message.channel.id
        });
        return;
      }
    }

    const content = message.content.trim();
    if (!content) return;

    logger.info('Discord message received', {
      author: message.author.tag,
      channelId: message.channel.id,
      contentPreview: content.substring(0, 50)
    });

    // Check for confirmation response
    const confirmResponse = parseConfirmationResponse(content);
    if (confirmResponse.isConfirmation) {
      this.handleConfirmationResponse(
        message.channel.id,
        message.author.id,
        confirmResponse.confirmed,
        confirmResponse.modifiedQuantity
      );
      return;
    }

    // Create and send inbound message
    const inboundMessage = createInboundMessage(
      'discord',
      message.author.id,
      message.channel.id,
      content,
      {
        senderName: message.author.tag,
        metadata: {
          messageId: message.id,
          guildId: message.guild?.id,
          guildName: message.guild?.name
        }
      }
    );

    this.wsServer.sendInboundMessage(inboundMessage);
  }

  /**
   * Handle button interaction for trade confirmation
   */
  private async handleButtonInteraction(interaction: ButtonInteraction): Promise<void> {
    // Check if user is allowed
    if (!this.isAllowedUser(interaction.user.id)) {
      await interaction.reply({
        content: 'You are not authorized to respond to trade proposals.',
        ephemeral: true
      });
      return;
    }

    const [action, proposalId] = interaction.customId.split(':');

    if (action === 'confirm' || action === 'reject') {
      const confirmed = action === 'confirm';

      logger.info('Discord button confirmation received', {
        proposalId,
        confirmed,
        userId: interaction.user.id
      });

      // Send confirmation to backend
      this.wsServer.sendConfirmationResponse(
        proposalId,
        confirmed,
        interaction.user.id,
        'discord'
      );

      // Update the message
      await interaction.update({
        content: confirmed
          ? `Trade ${proposalId} CONFIRMED by ${interaction.user.tag}`
          : `Trade ${proposalId} REJECTED by ${interaction.user.tag}`,
        components: []
      });

      // Remove from pending
      this.pendingProposals.delete(proposalId);
    }
  }

  /**
   * Handle text-based confirmation response
   */
  private handleConfirmationResponse(
    channelId: string,
    userId: string,
    confirmed: boolean,
    modifiedQuantity?: number
  ): void {
    // Find pending proposal for this channel
    const proposals = Array.from(this.pendingProposals.entries());
    const latestProposal = proposals.find(([_, p]) => p.channelId === channelId);

    if (latestProposal) {
      const [proposalKey, proposal] = latestProposal;

      logger.info('Discord text confirmation received', {
        proposalId: proposal.proposalId,
        confirmed,
        modifiedQuantity
      });

      this.wsServer.sendConfirmationResponse(
        proposal.proposalId,
        confirmed,
        userId,
        'discord',
        modifiedQuantity
      );

      this.pendingProposals.delete(proposalKey);
    } else {
      // Forward anyway
      this.wsServer.sendConfirmationResponse(
        'unknown',
        confirmed,
        userId,
        'discord',
        modifiedQuantity
      );
    }
  }

  /**
   * Handle outbound message from backend
   */
  private handleOutboundMessage(message: OutboundMessage): void {
    // Track if this is a proposal notification
    const isProposal = message.content.includes('TRADE PROPOSAL');
    let proposalId: string | undefined;

    if (isProposal) {
      const proposalMatch = message.content.match(/\[([^\]]+)\]/);
      if (proposalMatch) {
        proposalId = proposalMatch[1];
        this.pendingProposals.set(proposalId, {
          proposalId,
          channelId: message.chatId
        });
      }
    }

    // Send message with buttons if it's a proposal
    if (isProposal && proposalId) {
      this.sendProposalMessage(message.chatId, message.content, proposalId).catch((error) => {
        logger.error('Failed to send Discord proposal message', { error });
      });
    } else {
      this.sendMessage(message.chatId, message.content).catch((error) => {
        logger.error('Failed to send Discord message', { error });
      });
    }
  }

  /**
   * Send a proposal message with confirmation buttons
   */
  async sendProposalMessage(channelId: string, content: string, proposalId: string): Promise<void> {
    const channel = await this.client.channels.fetch(channelId);

    if (!channel || !channel.isTextBased()) {
      throw new Error(`Channel ${channelId} not found or not text-based`);
    }

    const textChannel = channel as TextChannel | DMChannel;

    // Create confirmation buttons
    const row = new ActionRowBuilder<ButtonBuilder>().addComponents(
      new ButtonBuilder()
        .setCustomId(`confirm:${proposalId}`)
        .setLabel('CONFIRM')
        .setStyle(ButtonStyle.Success)
        .setEmoji(''),
      new ButtonBuilder()
        .setCustomId(`reject:${proposalId}`)
        .setLabel('REJECT')
        .setStyle(ButtonStyle.Danger)
        .setEmoji('')
    );

    // Format content with code block for terminal-like appearance
    const formattedContent = `\`\`\`\n${content}\n\`\`\``;

    try {
      const sentMessage = await textChannel.send({
        content: formattedContent,
        components: [row]
      });

      // Update pending proposal with message ID
      const proposal = this.pendingProposals.get(proposalId);
      if (proposal) {
        proposal.messageId = sentMessage.id;
      }

      logger.debug('Discord proposal message sent', {
        channelId,
        proposalId,
        messageId: sentMessage.id
      });

      // Set timeout to disable buttons
      setTimeout(async () => {
        try {
          const msg = await textChannel.messages.fetch(sentMessage.id);
          if (msg.editable) {
            await msg.edit({
              content: formattedContent + '\n*Proposal expired*',
              components: []
            });
          }
        } catch {
          // Message may have been deleted
        }
      }, BUTTON_TIMEOUT_MS);

    } catch (error) {
      logger.error('Failed to send Discord proposal message', { error, channelId });
      throw error;
    }
  }

  /**
   * Send a regular message to a channel
   */
  async sendMessage(channelId: string, content: string): Promise<void> {
    const channel = await this.client.channels.fetch(channelId);

    if (!channel || !channel.isTextBased()) {
      throw new Error(`Channel ${channelId} not found or not text-based`);
    }

    const textChannel = channel as TextChannel | DMChannel;

    try {
      await textChannel.send(content);
      logger.debug('Discord message sent', { channelId });
    } catch (error) {
      logger.error('Failed to send Discord message', { error, channelId });
      throw error;
    }
  }

  /**
   * Send a DM to a user
   */
  async sendDM(userId: string, content: string): Promise<void> {
    try {
      const user = await this.client.users.fetch(userId);
      await user.send(content);
      logger.debug('Discord DM sent', { userId });
    } catch (error) {
      logger.error('Failed to send Discord DM', { error, userId });
      throw error;
    }
  }

  /**
   * Add channel to allowlist
   */
  addAllowedChannel(channelId: string): void {
    this.allowedChannels.add(channelId);
    logger.info('Added Discord allowed channel', { channelId });
  }

  /**
   * Remove channel from allowlist
   */
  removeAllowedChannel(channelId: string): void {
    this.allowedChannels.delete(channelId);
    logger.info('Removed Discord allowed channel', { channelId });
  }

  /**
   * Add user to allowlist
   */
  addAllowedUser(userId: string): void {
    this.allowedUsers.add(userId);
    logger.info('Added Discord allowed user', { userId });
  }

  /**
   * Remove user from allowlist
   */
  removeAllowedUser(userId: string): void {
    this.allowedUsers.delete(userId);
    logger.info('Removed Discord allowed user', { userId });
  }

  /**
   * Check if connected
   */
  isConnected(): boolean {
    return this.client.isReady();
  }

  /**
   * Get bot user info
   */
  getBotInfo(): { username: string; id: string } | null {
    if (!this.client.user) return null;
    return {
      username: this.client.user.tag,
      id: this.client.user.id
    };
  }

  /**
   * Disconnect from Discord
   */
  async disconnect(): Promise<void> {
    this.isShuttingDown = true;
    this.wsServer.updatePlatformStatus('discord', 'disconnected');

    try {
      await this.client.destroy();
      logger.info('Discord bot disconnected');
    } catch (error) {
      logger.error('Error disconnecting Discord bot', { error });
    }
  }
}
