/**
 * WebSocket Server for Woden Messaging Gateway
 *
 * Handles bidirectional communication between the gateway and backend,
 * as well as internal message routing between platform clients.
 */

import { WebSocket, WebSocketServer as WSServer } from 'ws';
import { EventEmitter } from 'events';
import { logger } from './index.js';
import {
  Platform,
  PlatformStatus,
  ConnectionStatus,
  InboundMessage,
  OutboundMessage,
  Notification,
  GatewayToBackendMessage,
  BackendToGatewayMessage,
  NotificationSendMessage,
  BroadcastSendMessage,
  OutboundMessagePayload
} from './types/messages.js';

// Reconnection configuration
const RECONNECT_INITIAL_DELAY_MS = 1000;
const RECONNECT_MAX_DELAY_MS = 30000;
const RECONNECT_MULTIPLIER = 2;
const HEARTBEAT_INTERVAL_MS = 30000;
const CONNECTION_TIMEOUT_MS = 10000;

// Message handler type
export type MessageHandler = (message: InboundMessage) => void;
export type NotificationHandler = (notification: Notification, recipients: { platform: Platform; chatId: string }[]) => void;
export type OutboundHandler = (message: OutboundMessage) => void;

export class WebSocketServer extends EventEmitter {
  private port: number;
  private backendUrl: string;
  private wss: WSServer | null = null;
  private backendSocket: WebSocket | null = null;
  private reconnectDelay: number = RECONNECT_INITIAL_DELAY_MS;
  private reconnectTimeout: NodeJS.Timeout | null = null;
  private heartbeatInterval: NodeJS.Timeout | null = null;
  private isShuttingDown: boolean = false;
  private gatewayId: string;
  private platformStatuses: Map<Platform, PlatformStatus> = new Map();
  private messageHandlers: Map<Platform, MessageHandler> = new Map();
  private outboundHandlers: Map<Platform, OutboundHandler> = new Map();

  constructor(port: number, backendUrl: string) {
    super();
    this.port = port;
    this.backendUrl = backendUrl;
    this.gatewayId = `gateway_${Date.now()}_${Math.random().toString(36).substring(2, 9)}`;
  }

  async start(): Promise<void> {
    return new Promise((resolve, reject) => {
      try {
        // Create WebSocket server for external clients (UI, etc.)
        this.wss = new WSServer({ port: this.port });

        this.wss.on('listening', () => {
          logger.info(`WebSocket server listening on port ${this.port}`);
          this.connectToBackend();
          resolve();
        });

        this.wss.on('connection', (ws, req) => {
          const clientId = `client_${Date.now()}`;
          logger.info(`New client connected: ${clientId}`, { ip: req.socket.remoteAddress });

          ws.on('message', (data) => {
            this.handleClientMessage(ws, clientId, data);
          });

          ws.on('close', () => {
            logger.info(`Client disconnected: ${clientId}`);
          });

          ws.on('error', (error) => {
            logger.error(`Client error: ${clientId}`, { error: error.message });
          });
        });

        this.wss.on('error', (error) => {
          logger.error('WebSocket server error', { error: error.message });
          reject(error);
        });

      } catch (error) {
        reject(error);
      }
    });
  }

  private connectToBackend(): void {
    if (this.isShuttingDown) return;

    logger.info(`Connecting to backend at ${this.backendUrl}`);

    try {
      this.backendSocket = new WebSocket(this.backendUrl);

      const connectionTimeout = setTimeout(() => {
        if (this.backendSocket?.readyState !== WebSocket.OPEN) {
          logger.warn('Backend connection timeout');
          this.backendSocket?.close();
          this.scheduleReconnect();
        }
      }, CONNECTION_TIMEOUT_MS);

      this.backendSocket.on('open', () => {
        clearTimeout(connectionTimeout);
        logger.info('Connected to backend');
        this.reconnectDelay = RECONNECT_INITIAL_DELAY_MS;

        // Send gateway connect message
        this.sendToBackend({
          type: 'gateway.connect',
          gatewayId: this.gatewayId,
          platforms: Array.from(this.platformStatuses.keys()),
          timestamp: Date.now()
        });

        // Start heartbeat
        this.startHeartbeat();

        this.emit('backendConnected');
      });

      this.backendSocket.on('message', (data) => {
        this.handleBackendMessage(data);
      });

      this.backendSocket.on('close', () => {
        logger.warn('Backend connection closed');
        this.stopHeartbeat();
        this.emit('backendDisconnected');
        if (!this.isShuttingDown) {
          this.scheduleReconnect();
        }
      });

      this.backendSocket.on('error', (error) => {
        logger.error('Backend connection error', { error: error.message });
        clearTimeout(connectionTimeout);
      });

    } catch (error) {
      logger.error('Failed to connect to backend', { error });
      this.scheduleReconnect();
    }
  }

  private scheduleReconnect(): void {
    if (this.isShuttingDown) return;

    if (this.reconnectTimeout) {
      clearTimeout(this.reconnectTimeout);
    }

    logger.info(`Scheduling reconnect in ${this.reconnectDelay}ms`);
    this.reconnectTimeout = setTimeout(() => {
      this.connectToBackend();
    }, this.reconnectDelay);

    // Exponential backoff
    this.reconnectDelay = Math.min(
      this.reconnectDelay * RECONNECT_MULTIPLIER,
      RECONNECT_MAX_DELAY_MS
    );
  }

  private startHeartbeat(): void {
    this.stopHeartbeat();
    this.heartbeatInterval = setInterval(() => {
      if (this.backendSocket?.readyState === WebSocket.OPEN) {
        this.sendToBackend({ type: 'ping', timestamp: Date.now() });
      }
    }, HEARTBEAT_INTERVAL_MS);
  }

  private stopHeartbeat(): void {
    if (this.heartbeatInterval) {
      clearInterval(this.heartbeatInterval);
      this.heartbeatInterval = null;
    }
  }

  private handleClientMessage(ws: WebSocket, clientId: string, data: WebSocket.RawData): void {
    try {
      const message = JSON.parse(data.toString());
      logger.debug('Received client message', { clientId, type: message.type });

      // Handle subscription requests
      if (message.type === 'subscribe') {
        // Client subscription handling for future WebSocket UI clients
        ws.send(JSON.stringify({ type: 'subscribed', channels: message.channels }));
      }

    } catch (error) {
      logger.error('Failed to parse client message', { clientId, error });
    }
  }

  private handleBackendMessage(data: WebSocket.RawData): void {
    try {
      const message = JSON.parse(data.toString()) as BackendToGatewayMessage;
      logger.debug('Received backend message', { type: message.type });

      switch (message.type) {
        case 'backend.connected':
          logger.info(`Backend connected, version: ${message.backendVersion}`);
          break;

        case 'pong':
          // Heartbeat response
          break;

        case 'message.outbound':
          this.handleOutboundMessage(message as OutboundMessagePayload);
          break;

        case 'notification.send':
          this.handleNotification(message as NotificationSendMessage);
          break;

        case 'broadcast.send':
          this.handleBroadcast(message as BroadcastSendMessage);
          break;

        default:
          logger.warn('Unknown backend message type', { type: (message as { type: string }).type });
      }

    } catch (error) {
      logger.error('Failed to parse backend message', { error });
    }
  }

  private handleOutboundMessage(payload: OutboundMessagePayload): void {
    const { message } = payload;
    const handler = this.outboundHandlers.get(message.platform);

    if (handler) {
      try {
        handler(message);
        logger.debug('Outbound message delivered', {
          platform: message.platform,
          recipientId: message.recipientId
        });
      } catch (error) {
        logger.error('Failed to deliver outbound message', {
          platform: message.platform,
          error
        });
      }
    } else {
      logger.warn('No handler registered for platform', { platform: message.platform });
    }
  }

  private handleNotification(payload: NotificationSendMessage): void {
    const { notification, recipients } = payload;

    for (const recipient of recipients) {
      const handler = this.outboundHandlers.get(recipient.platform);
      if (handler) {
        // Convert notification to outbound message
        const content = this.formatNotification(notification);
        const outbound = {
          id: `notif_${Date.now()}`,
          timestamp: Date.now(),
          platform: recipient.platform,
          direction: 'outbound' as const,
          recipientId: recipient.chatId,
          chatId: recipient.chatId,
          content
        };
        handler(outbound);
      }
    }
  }

  private handleBroadcast(payload: BroadcastSendMessage): void {
    for (const platform of payload.platforms) {
      const handler = this.outboundHandlers.get(platform);
      if (handler) {
        // Broadcast to registered handler (platform-specific implementation needed)
        logger.info('Broadcast received', { platform, content: payload.content });
      }
    }
  }

  private formatNotification(notification: Notification): string {
    switch (notification.type) {
      case 'trade_proposal':
        return [
          `TRADE PROPOSAL [${notification.proposalId}]`,
          `${notification.side} ${notification.quantity} ${notification.symbol}`,
          notification.price ? `@ $${notification.price.toFixed(2)}` : '',
          `Confidence: ${Math.round(notification.confidence * 100)}%`,
          '',
          notification.reasoning,
          '',
          `Reply YES to confirm, NO to reject`
        ].filter(Boolean).join('\n');

      case 'trade_executed':
        return [
          `ORDER EXECUTED`,
          `${notification.side} ${notification.quantity} ${notification.symbol}`,
          `@ $${notification.executedPrice.toFixed(2)}`
        ].join('\n');

      case 'position_alert':
        return [
          `ALERT: ${notification.alertType.toUpperCase()}`,
          `${notification.symbol}: $${notification.currentPrice.toFixed(2)}`
        ].join('\n');

      case 'system_notification':
        return `[${notification.level.toUpperCase()}] ${notification.title}\n${notification.message}`;

      default:
        return JSON.stringify(notification);
    }
  }

  // Public API methods

  /**
   * Register a platform with the gateway
   */
  registerPlatform(platform: Platform, status: ConnectionStatus = 'disconnected'): void {
    this.platformStatuses.set(platform, {
      platform,
      status,
      lastSeen: Date.now()
    });
    this.notifyPlatformStatus(platform);
  }

  /**
   * Update platform connection status
   */
  updatePlatformStatus(platform: Platform, status: ConnectionStatus, error?: string): void {
    const existing = this.platformStatuses.get(platform);
    this.platformStatuses.set(platform, {
      platform,
      status,
      lastSeen: Date.now(),
      error
    });

    if (existing?.status !== status) {
      logger.info('Platform status changed', { platform, from: existing?.status, to: status });
      this.notifyPlatformStatus(platform);
    }
  }

  private notifyPlatformStatus(platform: Platform): void {
    const status = this.platformStatuses.get(platform);
    if (status) {
      this.sendToBackend({
        type: 'platform.status',
        status,
        timestamp: Date.now()
      });
    }
  }

  /**
   * Register message handler for a platform
   */
  registerMessageHandler(platform: Platform, handler: MessageHandler): void {
    this.messageHandlers.set(platform, handler);
  }

  /**
   * Register outbound message handler for a platform
   */
  registerOutboundHandler(platform: Platform, handler: OutboundHandler): void {
    this.outboundHandlers.set(platform, handler);
  }

  /**
   * Send inbound message to backend
   */
  sendInboundMessage(message: InboundMessage): void {
    this.sendToBackend({
      type: 'message.inbound',
      message
    });
    logger.debug('Inbound message sent to backend', {
      platform: message.platform,
      senderId: message.senderId
    });
  }

  /**
   * Send confirmation response to backend
   */
  sendConfirmationResponse(
    proposalId: string,
    confirmed: boolean,
    senderId: string,
    platform: Platform,
    modifiedQuantity?: number
  ): void {
    this.sendToBackend({
      type: 'confirmation.response',
      proposalId,
      confirmed,
      senderId,
      platform,
      modifiedQuantity,
      timestamp: Date.now()
    });
    logger.info('Confirmation response sent', { proposalId, confirmed, platform });
  }

  /**
   * Send stop signal to backend (cancels any running agent task)
   */
  sendStopSignal(): void {
    this.sendToBackend({ type: 'stop', timestamp: Date.now() });
    logger.info('Stop signal sent to backend');
  }

  /**
   * Get current platform status
   */
  getPlatformStatus(platform: Platform): PlatformStatus | undefined {
    return this.platformStatuses.get(platform);
  }

  /**
   * Check if backend is connected
   */
  isBackendConnected(): boolean {
    return this.backendSocket?.readyState === WebSocket.OPEN;
  }

  /**
   * Send message to backend
   */
  private sendToBackend(message: GatewayToBackendMessage): void {
    if (this.backendSocket?.readyState === WebSocket.OPEN) {
      this.backendSocket.send(JSON.stringify(message));
    } else {
      logger.warn('Cannot send to backend - not connected', { type: message.type });
    }
  }

  /**
   * Broadcast to all connected clients
   */
  broadcastToClients(message: object): void {
    if (!this.wss) return;

    const data = JSON.stringify(message);
    this.wss.clients.forEach((client) => {
      if (client.readyState === WebSocket.OPEN) {
        client.send(data);
      }
    });
  }

  /**
   * Stop the WebSocket server
   */
  async stop(): Promise<void> {
    this.isShuttingDown = true;

    // Stop heartbeat
    this.stopHeartbeat();

    // Clear reconnect timeout
    if (this.reconnectTimeout) {
      clearTimeout(this.reconnectTimeout);
      this.reconnectTimeout = null;
    }

    // Send disconnect message
    if (this.backendSocket?.readyState === WebSocket.OPEN) {
      this.sendToBackend({
        type: 'gateway.disconnect',
        gatewayId: this.gatewayId,
        reason: 'shutdown',
        timestamp: Date.now()
      });
    }

    // Close backend connection
    if (this.backendSocket) {
      this.backendSocket.close();
      this.backendSocket = null;
    }

    // Close server
    return new Promise((resolve) => {
      if (this.wss) {
        this.wss.close(() => {
          logger.info('WebSocket server closed');
          resolve();
        });
      } else {
        resolve();
      }
    });
  }
}
