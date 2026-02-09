/**
 * WhatsApp Client using Baileys
 *
 * Handles WhatsApp integration with:
 * - QR code authentication
 * - Message sending/receiving
 * - Connection management with reconnection
 * - Sender allowlist for security
 * - Session persistence to backend API
 */

import {
  makeWASocket,
  DisconnectReason,
  WASocket,
  ConnectionState,
  MessageUpsertType,
  WAMessage,
  AuthenticationCreds,
  AuthenticationState,
  SignalDataTypeMap,
  initAuthCreds,
  BufferJSON
} from '@whiskeysockets/baileys';
import { Boom } from '@hapi/boom';
import pino from 'pino';
import { mkdir, readFile, writeFile, unlink } from 'fs/promises';
import { existsSync } from 'fs';
import { join } from 'path';
import { logger } from '../index.js';
import { WebSocketServer } from '../server.js';
import { QRAuthHandler } from './qr.js';
import {
  Platform,
  createInboundMessage,
  parseConfirmationResponse,
  OutboundMessage
} from '../types/messages.js';

/**
 * Create a pino logger for Baileys at warn level.
 * Baileys expects pino's (obj, msg?) signature — Winston's (msg, ...meta)
 * causes [object Object] log spam. Using actual pino avoids format mismatches.
 */
function createBaileysLogger() {
  return pino({ level: 'warn' });
}

// Backend API configuration for session persistence
const BACKEND_API_URL = process.env.BACKEND_API_URL || 'http://localhost:8765';

// Reconnection configuration — exponential backoff: 1s, 2s, 4s, 8s... max 5 min
const MAX_RECONNECT_ATTEMPTS = 20;
const RECONNECT_BASE_MS = 1000;
const RECONNECT_MAX_MS = 5 * 60 * 1000; // 5 minutes
const CONNECTION_TIMEOUT_MS = 60000;

// Message throttling
const MESSAGE_COOLDOWN_MS = 1000;

export interface WhatsAppClientConfig {
  sessionPath: string;
  allowlist: string[];
  backendApiUrl?: string;
}

/**
 * Session data structure for backend persistence
 */
interface SessionData {
  creds: AuthenticationCreds;
  keys: Record<string, any>;
}

/**
 * Create a custom auth state that persists to backend API
 * with local file fallback for reliability
 */
async function useBackendAuthState(
  sessionPath: string,
  backendUrl: string,
  phoneNumber?: string
): Promise<{ state: AuthenticationState; saveCreds: () => Promise<void> }> {
  // In-memory storage for keys
  const keys: Record<string, any> = {};
  let creds: AuthenticationCreds = initAuthCreds();
  let currentPhoneNumber = phoneNumber;

  // Derive gateway's own phone from local creds — allowlist phone (user's phone)
  // differs from the gateway's WhatsApp ID used for backend session storage.
  if (currentPhoneNumber) {
    const credsPath = join(sessionPath, 'creds.json');
    if (existsSync(credsPath)) {
      try {
        const raw = await readFile(credsPath, 'utf-8');
        const parsed = JSON.parse(raw, BufferJSON.reviver);
        const meId = (parsed.creds || parsed)?.me?.id;
        if (meId) {
          const [local, domain] = meId.split('@');
          if (domain !== 'lid') {
            currentPhoneNumber = local.replace(/[^\d]/g, '');
          }
        }
      } catch {
        // Ignore — will fall through to backend load with original phone
      }
    }
  }

  // Try to load from backend first
  let loadedFromBackend = false;
  if (currentPhoneNumber) {
    try {
      const response = await fetch(`${backendUrl}/api/whatsapp/session/${currentPhoneNumber}`);
      if (response.ok) {
        const data = await response.json() as { session_data?: string };
        if (data.session_data) {
          const parsed = JSON.parse(data.session_data, BufferJSON.reviver);
          creds = parsed.creds;
          Object.assign(keys, parsed.keys || {});
          loadedFromBackend = true;
          logger.info('Loaded WhatsApp session from backend', { phone: currentPhoneNumber });
        }
      }
    } catch (error) {
      logger.warn('Failed to load session from backend, trying local', { error: (error as Error).message });
    }
  }

  // Fallback to local file if backend failed
  if (!loadedFromBackend) {
    const credsPath = join(sessionPath, 'creds.json');
    if (existsSync(credsPath)) {
      try {
        const fileData = await readFile(credsPath, 'utf-8');
        const parsed = JSON.parse(fileData, BufferJSON.reviver);
        // New format: { creds, keys }. Old format: raw creds object.
        if (parsed.creds && typeof parsed.creds === 'object' && parsed.creds.noiseKey) {
          creds = parsed.creds;
          Object.assign(keys, parsed.keys || {});
          logger.info('Loaded WhatsApp session from local file (full)');
        } else {
          // Backward compat: old creds-only format
          creds = parsed;
          logger.info('Loaded WhatsApp session from local file (creds only)');
        }
      } catch (error) {
        logger.warn('Failed to load local session, starting fresh', { error: (error as Error).message });
        creds = initAuthCreds();
      }
    } else {
      creds = initAuthCreds();
    }

    // Keys missing from local file — try to recover from backend using
    // the gateway's own phone (extracted from local creds), which is
    // the phone used when saving to the backend.
    if (Object.keys(keys).length === 0 && creds.me?.id) {
      const [local, domain] = creds.me.id.split('@');
      if (domain !== 'lid') {
        const gatewayPhone = local.replace(/[^\d]/g, '');
        try {
          const response = await fetch(`${backendUrl}/api/whatsapp/session/${gatewayPhone}`);
          if (response.ok) {
            const data = await response.json() as { session_data?: string };
            if (data.session_data) {
              const backendParsed = JSON.parse(data.session_data, BufferJSON.reviver);
              Object.assign(keys, backendParsed.keys || {});
              if (Object.keys(keys).length > 0) {
                logger.info('Recovered Signal keys from backend', {
                  phone: gatewayPhone,
                  keyCount: Object.keys(keys).length
                });
              }
            }
          }
        } catch (error) {
          logger.warn('Failed to recover keys from backend', { error: (error as Error).message });
        }
      }
    }
  }

  // Save credentials to both backend and local file
  const saveCreds = async (): Promise<void> => {
    // Save to local file first (immediate fallback)
    const credsPath = join(sessionPath, 'creds.json');
    try {
      await mkdir(sessionPath, { recursive: true });
      await writeFile(credsPath, JSON.stringify({ creds, keys }, BufferJSON.replacer, 2));
    } catch (error) {
      logger.error('Failed to save local session', { error: (error as Error).message });
    }

    // Extract phone number from creds if available (skip LID format)
    if (creds.me?.id) {
      const [local, domain] = creds.me.id.split('@');
      if (domain !== 'lid') {
        currentPhoneNumber = local.replace(/[^\d]/g, '');
      }
    }

    // Save to backend if we have a phone number
    if (currentPhoneNumber) {
      try {
        const sessionData: SessionData = { creds, keys };
        const response = await fetch(`${backendUrl}/api/whatsapp/session`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            phone_number: currentPhoneNumber,
            session_data: JSON.stringify(sessionData, BufferJSON.replacer)
          })
        });

        if (response.ok) {
          logger.debug('Saved WhatsApp session to backend', { phone: currentPhoneNumber });
        } else {
          logger.warn('Backend session save failed', { status: response.status });
        }
      } catch (error) {
        logger.warn('Failed to save session to backend', { error: (error as Error).message });
      }
    }
  };

  // Debounce key saves — signal key exchanges fire 30+ times during handshake.
  // In-memory keys update immediately; persistence coalesces into one save.
  let saveTimeout: ReturnType<typeof setTimeout> | null = null;

  function debouncedSave() {
    if (saveTimeout) clearTimeout(saveTimeout);
    saveTimeout = setTimeout(() => {
      saveTimeout = null;
      saveCreds().catch(err => logger.error('Debounced save failed', { error: (err as Error).message }));
    }, 2000);
  }

  return {
    state: {
      creds,
      keys: {
        get: <T extends keyof SignalDataTypeMap>(type: T, ids: string[]) => {
          const data: { [id: string]: SignalDataTypeMap[T] } = {};
          for (const id of ids) {
            const key = `${type}-${id}`;
            if (keys[key]) {
              data[id] = keys[key] as SignalDataTypeMap[T];
            }
          }
          return data;
        },
        set: async (data: Record<string, Record<string, any>>) => {
          for (const category in data) {
            for (const id in data[category]) {
              const key = `${category}-${id}`;
              if (data[category][id]) {
                keys[key] = data[category][id];
              } else {
                delete keys[key];
              }
            }
          }
          debouncedSave();
        }
      }
    },
    saveCreds
  };
}

export class WhatsAppClient {
  private socket: WASocket | null = null;
  private sessionPath: string;
  private backendApiUrl: string;
  private allowlist: Set<string>;
  private wsServer: WebSocketServer;
  private qrHandler: QRAuthHandler;
  private reconnectAttempts: number = 0;
  private isConnecting: boolean = false;
  private isShuttingDown: boolean = false;
  private lastMessageTime: Map<string, number> = new Map();
  private pendingProposals: Map<string, { proposalId: string; chatId: string }> = new Map();
  private sentMessageIds: Set<string> = new Set();
  private connectionTimeout: NodeJS.Timeout | null = null;
  private currentPhoneNumber: string | undefined;

  constructor(sessionPath: string, allowlist: string[], wsServer: WebSocketServer) {
    this.sessionPath = sessionPath;
    this.backendApiUrl = BACKEND_API_URL;
    this.allowlist = new Set(allowlist.map(id => this.normalizePhoneNumber(id)));
    this.wsServer = wsServer;
    this.qrHandler = new QRAuthHandler();

    // Use first allowlisted number as default phone for session lookup
    if (allowlist.length > 0) {
      this.currentPhoneNumber = this.normalizePhoneNumber(allowlist[0]);
    }

    // Register with WebSocket server
    this.wsServer.registerPlatform('whatsapp', 'disconnected');
    this.wsServer.registerOutboundHandler('whatsapp', this.handleOutboundMessage.bind(this));
  }

  /**
   * Normalize phone number to consistent format
   */
  private normalizePhoneNumber(phone: string): string {
    // Remove any non-digit characters except + at start
    let normalized = phone.replace(/[^\d+]/g, '');
    // Remove leading + if present
    if (normalized.startsWith('+')) {
      normalized = normalized.substring(1);
    }
    return normalized;
  }

  /**
   * Extract phone number from JID.
   * Handles both standard format (number@s.whatsapp.net) and
   * v7 LID format (xxx@lid) by falling back to empty string for LIDs.
   */
  private extractPhoneFromJid(jid: string): string {
    const [local, domain] = jid.split('@');
    // LID JIDs don't contain a phone number
    if (domain === 'lid') return '';
    return this.normalizePhoneNumber(local);
  }

  /**
   * Check if sender is in allowlist
   */
  private isAllowedSender(jid: string): boolean {
    if (this.allowlist.size === 0) {
      logger.warn('WhatsApp allowlist is empty - allowing all senders');
      return true;
    }
    const phone = this.extractPhoneFromJid(jid);
    return this.allowlist.has(phone);
  }

  /**
   * Connect to WhatsApp
   */
  async connect(): Promise<void> {
    if (this.isConnecting) {
      logger.warn('WhatsApp connection already in progress');
      return;
    }

    this.isConnecting = true;
    this.isShuttingDown = false;

    try {
      // Close previous socket if it exists to prevent overlapping connections
      if (this.socket) {
        this.socket.end(undefined);
        this.socket = null;
      }

      // Ensure session directory exists
      await mkdir(this.sessionPath, { recursive: true });

      // Load auth state from backend with local fallback
      const { state, saveCreds } = await useBackendAuthState(
        this.sessionPath,
        this.backendApiUrl,
        this.currentPhoneNumber
      );

      // Create socket
      this.socket = makeWASocket({
        auth: state,
        logger: createBaileysLogger(),
        browser: ['Woden', 'Chrome', '120.0.0'],
        connectTimeoutMs: CONNECTION_TIMEOUT_MS,
        defaultQueryTimeoutMs: 60000,
        keepAliveIntervalMs: 30000,
        markOnlineOnConnect: false, // Don't show as online
        retryRequestDelayMs: 250,
        generateHighQualityLinkPreview: false
      });

      // Set up event handlers
      this.setupEventHandlers(saveCreds);

      // Set connection timeout
      this.connectionTimeout = setTimeout(() => {
        if (!this.socket || !this.socket.user) {
          logger.error('WhatsApp connection timeout');
          this.handleDisconnect('Connection timeout');
        }
      }, CONNECTION_TIMEOUT_MS);

    } catch (error) {
      this.isConnecting = false;
      logger.error('Failed to connect to WhatsApp', { error });
      throw error;
    }
  }

  /**
   * Set up Baileys event handlers
   */
  private setupEventHandlers(saveCreds: () => Promise<void>): void {
    if (!this.socket) return;

    // Connection state updates
    this.socket.ev.on('connection.update', (update: Partial<ConnectionState>) => {
      this.handleConnectionUpdate(update);
    });

    // Credentials update
    this.socket.ev.on('creds.update', saveCreds);

    // Message received
    this.socket.ev.on('messages.upsert', ({ messages, type }: { messages: WAMessage[]; type: MessageUpsertType }) => {
      this.handleMessagesUpsert(messages, type);
    });
  }

  /**
   * Handle connection state updates
   */
  private handleConnectionUpdate(update: Partial<ConnectionState>): void {
    const { connection, lastDisconnect, qr } = update;

    // Handle QR code
    if (qr) {
      logger.info('QR code received, displaying in terminal');
      this.qrHandler.displayQR(qr);
      this.wsServer.updatePlatformStatus('whatsapp', 'connecting');
    }

    // Handle connection state
    if (connection === 'close') {
      const statusCode = (lastDisconnect?.error as Boom)?.output?.statusCode;
      const reason = DisconnectReason[statusCode] || 'Unknown';

      logger.warn('WhatsApp connection closed', { statusCode, reason });
      this.clearConnectionTimeout();

      // Determine if we should reconnect
      const shouldReconnect = statusCode !== DisconnectReason.loggedOut
        && statusCode !== DisconnectReason.connectionReplaced;

      if (shouldReconnect && !this.isShuttingDown) {
        this.handleDisconnect(reason);
      } else if (statusCode === DisconnectReason.loggedOut) {
        logger.info('Logged out from WhatsApp, need to re-authenticate');
        this.wsServer.updatePlatformStatus('whatsapp', 'disconnected', 'Logged out');
        this.qrHandler.clear();
      } else if (statusCode === DisconnectReason.connectionReplaced) {
        logger.warn('Connection replaced by another session — not reconnecting');
        this.wsServer.updatePlatformStatus('whatsapp', 'disconnected', 'Replaced by another session');
      }
    }

    if (connection === 'open') {
      // Extract phone number from connected user
      // v7 may return LID format for user.id — try user.id first, strip @lid if needed
      const userId = this.socket?.user?.id;
      if (userId) {
        const [local, domain] = userId.split('@');
        if (domain === 'lid') {
          // LID doesn't contain a phone number; keep existing currentPhoneNumber
          logger.info('WhatsApp connected successfully (LID format)', { lid: userId });
        } else {
          this.currentPhoneNumber = local.replace(/[^\d]/g, '');
          logger.info('WhatsApp connected successfully', { phone: this.currentPhoneNumber });
        }
      } else {
        logger.info('WhatsApp connected successfully');
      }
      this.clearConnectionTimeout();
      this.isConnecting = false;
      this.reconnectAttempts = 0;
      this.qrHandler.clear();
      this.wsServer.updatePlatformStatus('whatsapp', 'connected');
    }

    if (connection === 'connecting') {
      this.wsServer.updatePlatformStatus('whatsapp', 'connecting');
    }
  }

  /**
   * Clear connection timeout
   */
  private clearConnectionTimeout(): void {
    if (this.connectionTimeout) {
      clearTimeout(this.connectionTimeout);
      this.connectionTimeout = null;
    }
  }

  /**
   * Handle disconnection and reconnection
   */
  private handleDisconnect(reason: string): void {
    this.isConnecting = false;
    this.wsServer.updatePlatformStatus('whatsapp', 'disconnected', reason);

    if (this.isShuttingDown) {
      logger.info('Shutdown in progress, not reconnecting');
      return;
    }

    if (this.reconnectAttempts >= MAX_RECONNECT_ATTEMPTS) {
      logger.error('Max reconnection attempts reached', {
        attempts: this.reconnectAttempts,
        maxAttempts: MAX_RECONNECT_ATTEMPTS
      });
      this.wsServer.updatePlatformStatus('whatsapp', 'error', 'Max reconnection attempts reached');
      return;
    }

    this.reconnectAttempts++;
    const delay = Math.min(
      RECONNECT_BASE_MS * Math.pow(2, this.reconnectAttempts - 1),
      RECONNECT_MAX_MS
    );

    logger.info('Scheduling WhatsApp reconnection', {
      attempt: this.reconnectAttempts,
      delayMs: delay
    });

    setTimeout(() => {
      if (!this.isShuttingDown) {
        this.connect().catch((error) => {
          logger.error('Reconnection failed', { error });
        });
      }
    }, delay);
  }

  /**
   * Handle incoming messages
   */
  private handleMessagesUpsert(messages: WAMessage[], type: MessageUpsertType): void {
    if (type !== 'notify' && type !== 'append') return;

    for (const msg of messages) {
      // Skip echoes of messages we sent from this gateway
      if (msg.key.id && this.sentMessageIds.has(msg.key.id)) {
        this.sentMessageIds.delete(msg.key.id);
        continue;
      }
      this.processIncomingMessage(msg);
    }
  }

  /**
   * Process a single incoming message
   */
  private processIncomingMessage(msg: WAMessage): void {
    logger.debug('Processing incoming message', {
      fromMe: msg.key.fromMe,
      remoteJid: msg.key.remoteJid,
      id: msg.key.id,
    });

    // Skip messages from self — UNLESS it's the self-chat (user talking to Woden)
    if (msg.key.fromMe) {
      const remoteJid = msg.key.remoteJid || '';
      const remotePhone = this.extractPhoneFromJid(remoteJid);
      // Self-chat: remoteJid is the user's own number
      const isSelfChat = remotePhone !== '' && (
        remotePhone === this.currentPhoneNumber ||
        this.allowlist.has(remotePhone)
      );
      if (!isSelfChat) return;
    }

    // Get sender JID — prefer standard JID, fall back from LID to participant
    let senderJid = msg.key.remoteJid;
    if (!senderJid) return;

    // v7 may send LID format; try remoteJid first, fall back to participant
    if (senderJid.endsWith('@lid') && msg.key.participant) {
      senderJid = msg.key.participant;
    }

    // Check allowlist — reject messages from unknown senders
    if (!this.isAllowedSender(senderJid)) {
      logger.warn('Message from non-allowlisted sender rejected', {
        sender: this.extractPhoneFromJid(senderJid)
      });
      return;
    }

    // Extract message content
    const content = this.extractMessageContent(msg);
    if (!content) {
      if (this.isAllowedSender(senderJid)) {
        logger.warn('Message from allowed sender has no content (possible decryption failure)', {
          sender: this.extractPhoneFromJid(senderJid),
          messageId: msg.key.id,
        });
      }
      return;
    }

    // Apply rate limiting per sender
    const now = Date.now();
    const lastTime = this.lastMessageTime.get(senderJid) || 0;
    if (now - lastTime < MESSAGE_COOLDOWN_MS) {
      logger.debug('Message rate limited', { sender: senderJid });
      return;
    }
    this.lastMessageTime.set(senderJid, now);

    // Get sender info
    const senderId = this.extractPhoneFromJid(senderJid);
    const senderName = msg.pushName || undefined;

    logger.info('WhatsApp message received', {
      sender: senderId,
      senderName,
      contentPreview: content.substring(0, 50)
    });

    // Check if this is a confirmation response
    const confirmResponse = parseConfirmationResponse(content);
    if (confirmResponse.isConfirmation) {
      this.handleConfirmationResponse(
        senderJid,
        senderId,
        confirmResponse.confirmed,
        confirmResponse.modifiedQuantity
      );
      return;
    }

    // If there are pending proposals and the reply wasn't recognized, send a hint
    if (this.pendingProposals.size > 0) {
      const pendingCount = this.pendingProposals.size;
      const hint = pendingCount > 1
        ? `You have ${pendingCount} pending proposals. Reply y/n or use a number like "1y" or "2n".`
        : `You have a pending proposal. Reply y to approve or n to reject.`;

      this.sendMessage(senderJid, hint).catch((error) => {
        logger.error('Failed to send reply hint', { error });
      });
    }

    // Create and send inbound message
    const inboundMessage = createInboundMessage(
      'whatsapp',
      senderId,
      senderJid,
      content,
      {
        senderName,
        metadata: {
          messageId: msg.key.id,
          timestamp: msg.messageTimestamp
        }
      }
    );

    this.wsServer.sendInboundMessage(inboundMessage);
  }

  /**
   * Extract text content from message
   */
  private extractMessageContent(msg: WAMessage): string | null {
    const message = msg.message;
    if (!message) return null;

    // Handle different message types
    if (message.conversation) {
      return message.conversation;
    }
    if (message.extendedTextMessage?.text) {
      return message.extendedTextMessage.text;
    }
    if (message.imageMessage?.caption) {
      return message.imageMessage.caption;
    }
    if (message.videoMessage?.caption) {
      return message.videoMessage.caption;
    }
    if (message.documentMessage?.caption) {
      return message.documentMessage.caption;
    }

    return null;
  }

  /**
   * Handle confirmation response for a trade proposal
   */
  private handleConfirmationResponse(
    chatId: string,
    senderId: string,
    confirmed: boolean,
    modifiedQuantity?: number
  ): void {
    // Find the most recent pending proposal for this chat
    // In a more sophisticated implementation, we'd track proposal per chat
    const proposals = Array.from(this.pendingProposals.entries());
    const latestProposal = proposals.find(([_, p]) => p.chatId === chatId);

    if (latestProposal) {
      const [proposalKey, proposal] = latestProposal;
      logger.info('Trade confirmation received', {
        proposalId: proposal.proposalId,
        confirmed,
        modifiedQuantity
      });

      this.wsServer.sendConfirmationResponse(
        proposal.proposalId,
        confirmed,
        senderId,
        'whatsapp',
        modifiedQuantity
      );

      // Remove from pending
      this.pendingProposals.delete(proposalKey);

      // Send acknowledgment
      const ackMessage = confirmed
        ? `Trade ${proposal.proposalId} confirmed${modifiedQuantity ? ` with quantity ${modifiedQuantity}` : ''}`
        : `Trade ${proposal.proposalId} rejected`;

      this.sendMessage(chatId, ackMessage).catch((error) => {
        logger.error('Failed to send confirmation acknowledgment', { error });
      });
    } else {
      // No pending proposal, but still forward to backend
      logger.info('Confirmation received without pending proposal', { confirmed });
      this.wsServer.sendConfirmationResponse(
        'unknown',
        confirmed,
        senderId,
        'whatsapp',
        modifiedQuantity
      );
    }
  }

  /**
   * Handle outbound message from backend
   */
  private handleOutboundMessage(message: OutboundMessage): void {
    // Track if this is a proposal notification
    if (message.content.includes('TRADE PROPOSAL')) {
      const proposalMatch = message.content.match(/\[([^\]]+)\]/);
      if (proposalMatch) {
        this.pendingProposals.set(proposalMatch[1], {
          proposalId: proposalMatch[1],
          chatId: message.chatId
        });
      }
    }

    this.sendMessage(message.chatId, message.content).catch((error) => {
      logger.error('Failed to send WhatsApp message', { error, chatId: message.chatId });
    });
  }

  /**
   * Send a message to a chat
   */
  async sendMessage(jid: string, content: string): Promise<void> {
    if (!this.socket) {
      throw new Error('WhatsApp not connected');
    }

    try {
      const tagged = `[WODEN]:\n${content}`;
      const sent = await this.socket.sendMessage(jid, { text: tagged });
      // Track sent message ID to filter echoes in upsert handler
      if (sent?.key?.id) {
        this.sentMessageIds.add(sent.key.id);
        setTimeout(() => this.sentMessageIds.delete(sent.key.id!), 60_000);
      }
      logger.debug('WhatsApp message sent', { recipient: this.extractPhoneFromJid(jid) });
    } catch (error) {
      logger.error('Failed to send WhatsApp message', { error });
      throw error;
    }
  }

  /**
   * Send a message to a phone number
   */
  async sendToPhone(phone: string, content: string): Promise<void> {
    const normalized = this.normalizePhoneNumber(phone);
    const jid = `${normalized}@s.whatsapp.net`;
    await this.sendMessage(jid, content);
  }

  /**
   * Add phone number to allowlist
   */
  addToAllowlist(phone: string): void {
    const normalized = this.normalizePhoneNumber(phone);
    this.allowlist.add(normalized);
    logger.info('Added to WhatsApp allowlist', { phone: normalized });
  }

  /**
   * Remove phone number from allowlist
   */
  removeFromAllowlist(phone: string): void {
    const normalized = this.normalizePhoneNumber(phone);
    this.allowlist.delete(normalized);
    logger.info('Removed from WhatsApp allowlist', { phone: normalized });
  }

  /**
   * Check if connected
   */
  isConnected(): boolean {
    return this.socket?.user !== undefined;
  }

  /**
   * Get connection state
   */
  getState(): string {
    if (!this.socket) return 'disconnected';
    if (this.isConnecting) return 'connecting';
    return this.socket.user !== undefined ? 'connected' : 'disconnected';
  }

  /**
   * Get the QR handler for event subscriptions
   */
  getQRHandler(): QRAuthHandler {
    return this.qrHandler;
  }

  /**
   * Force reconnect by clearing stale session and starting fresh.
   * Use when auto-reconnect has exhausted retries and the session is stale.
   * Deletes creds.json so Baileys starts a fresh QR flow.
   */
  async forceReconnect(): Promise<void> {
    // End existing socket if any
    if (this.socket) {
      this.socket.end(undefined);
      this.socket = null;
    }

    this.isConnecting = false;
    this.isShuttingDown = false;

    // Delete local creds to force fresh QR
    const credsPath = join(this.sessionPath, 'creds.json');
    try {
      await unlink(credsPath);
      logger.info('Deleted stale creds.json for fresh QR flow');
    } catch (err: any) {
      if (err.code !== 'ENOENT') {
        logger.warn('Failed to delete creds.json', { error: err.message });
      }
    }

    // Reset reconnect counter so connect() doesn't bail
    this.reconnectAttempts = 0;

    // Clear old QR state
    this.qrHandler.clear();

    // Start fresh connection — Baileys will emit QR since there are no creds
    await this.connect();
  }

  /**
   * Disconnect from WhatsApp
   */
  async disconnect(): Promise<void> {
    this.isShuttingDown = true;
    this.clearConnectionTimeout();
    this.qrHandler.clear();

    if (this.socket) {
      try {
        await this.socket.logout();
        logger.info('Logged out from WhatsApp');
      } catch (error) {
        // Ignore logout errors during shutdown
        logger.debug('Error during WhatsApp logout', { error });
      }

      this.socket.end(undefined);
      this.socket = null;
    }

    this.wsServer.updatePlatformStatus('whatsapp', 'disconnected');
  }
}
