/**
 * HTTP API Server for Woden Gateway
 *
 * Provides REST API endpoints for WhatsApp QR authentication and status.
 * Runs alongside the WebSocket server to allow frontend to poll for QR codes.
 */

import { createServer, IncomingMessage, ServerResponse } from 'http';
import { logger } from './index.js';
import type { WhatsAppClient } from './whatsapp/client.js';
import type { TelegramBot } from './telegram/bot.js';
import { generateQRString } from './whatsapp/qr.js';

// CORS headers for frontend access
const CORS_HEADERS = {
  'Access-Control-Allow-Origin': '*',
  'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
  'Access-Control-Allow-Headers': 'Content-Type, Authorization',
  'Content-Type': 'application/json',
};

interface APIServerConfig {
  port: number;
  whatsappClient: WhatsAppClient | null;
  telegramBot?: TelegramBot | null;
}

export class APIServer {
  private port: number;
  private server: ReturnType<typeof createServer> | null = null;
  private whatsappClient: WhatsAppClient | null = null;
  private telegramBot: TelegramBot | null = null;
  private currentQRData: string | null = null;
  private qrTimestamp: number = 0;

  constructor(config: APIServerConfig) {
    this.port = config.port;
    this.whatsappClient = config.whatsappClient;
    this.telegramBot = config.telegramBot ?? null;
  }

  /**
   * Update the WhatsApp client reference (set after client is created)
   */
  setWhatsAppClient(client: WhatsAppClient | null): void {
    this.whatsappClient = client;
  }

  /**
   * Update the Telegram bot reference (set after bot is created)
   */
  setTelegramBot(bot: TelegramBot | null): void {
    this.telegramBot = bot;
  }

  /**
   * Update current QR data (called when QR is generated)
   */
  updateQRData(qrData: string | null): void {
    this.currentQRData = qrData;
    this.qrTimestamp = qrData ? Date.now() : 0;
  }

  /**
   * Start the HTTP API server
   */
  async start(): Promise<void> {
    return new Promise((resolve, reject) => {
      this.server = createServer((req, res) => this.handleRequest(req, res));

      this.server.on('error', (error) => {
        logger.error('API server error', { error: (error as Error).message });
        reject(error);
      });

      this.server.listen(this.port, () => {
        logger.info(`HTTP API server listening on port ${this.port}`);
        resolve();
      });
    });
  }

  /**
   * Stop the HTTP API server
   */
  async stop(): Promise<void> {
    return new Promise((resolve) => {
      if (this.server) {
        this.server.close(() => {
          logger.info('HTTP API server stopped');
          resolve();
        });
      } else {
        resolve();
      }
    });
  }

  /**
   * Handle incoming HTTP requests
   */
  private handleRequest(req: IncomingMessage, res: ServerResponse): void {
    const url = req.url || '/';
    const method = req.method || 'GET';

    // Handle CORS preflight
    if (method === 'OPTIONS') {
      res.writeHead(204, CORS_HEADERS);
      res.end();
      return;
    }

    // Route requests
    if (url === '/api/whatsapp/qr' && method === 'GET') {
      this.handleGetQR(req, res);
    } else if (url === '/api/whatsapp/status' && method === 'GET') {
      this.handleGetStatus(req, res);
    } else if (url === '/api/whatsapp/disconnect' && method === 'POST') {
      this.handleDisconnect(req, res);
    } else if (url === '/api/whatsapp/reconnect' && method === 'POST') {
      this.handleReconnect(req, res);
    } else if (url === '/api/health' && method === 'GET') {
      this.handleHealth(req, res);
    } else {
      this.sendJSON(res, 404, { error: 'Not found', path: url });
    }
  }

  /**
   * GET /api/whatsapp/qr - Get current QR code data
   */
  private async handleGetQR(_req: IncomingMessage, res: ServerResponse): Promise<void> {
    if (!this.whatsappClient) {
      this.sendJSON(res, 200, {
        hasQR: false,
        enabled: false,
        status: 'disabled',
      });
      return;
    }

    const state = this.whatsappClient.getState();

    // If connected, no QR needed
    if (state === 'connected') {
      this.sendJSON(res, 200, {
        hasQR: false,
        status: 'connected',
        message: 'Already connected, no QR code needed',
      });
      return;
    }

    // Check if we have current QR data
    if (!this.currentQRData) {
      this.sendJSON(res, 200, {
        hasQR: false,
        status: state,
        message: state === 'connecting' ? 'Waiting for QR code...' : 'Not connecting',
      });
      return;
    }

    // Generate ASCII QR for terminal display
    const qrAscii = await generateQRString(this.currentQRData);

    // Calculate expiry (QR expires after 2 minutes)
    const expiresAt = this.qrTimestamp + 120000;
    const expiresIn = Math.max(0, expiresAt - Date.now());

    this.sendJSON(res, 200, {
      hasQR: true,
      qrData: this.currentQRData,
      qrAscii: qrAscii,
      status: state,
      generatedAt: this.qrTimestamp,
      expiresAt: expiresAt,
      expiresIn: expiresIn,
    });
  }

  /**
   * GET /api/whatsapp/status - Get WhatsApp connection status
   */
  private handleGetStatus(_req: IncomingMessage, res: ServerResponse): void {
    if (!this.whatsappClient) {
      this.sendJSON(res, 200, {
        enabled: false,
        status: 'disabled',
        message: 'WhatsApp integration not enabled',
      });
      return;
    }

    const state = this.whatsappClient.getState();
    const isConnected = this.whatsappClient.isConnected();

    this.sendJSON(res, 200, {
      enabled: true,
      status: state,
      connected: isConnected,
      hasActiveQR: this.currentQRData !== null,
      qrExpiresIn: this.currentQRData ? Math.max(0, (this.qrTimestamp + 120000) - Date.now()) : null,
    });
  }

  /**
   * POST /api/whatsapp/disconnect - Disconnect WhatsApp session
   */
  private async handleDisconnect(_req: IncomingMessage, res: ServerResponse): Promise<void> {
    if (!this.whatsappClient) {
      this.sendJSON(res, 503, { error: 'WhatsApp not enabled' });
      return;
    }

    try {
      await this.whatsappClient.disconnect();
      this.currentQRData = null;
      this.qrTimestamp = 0;

      this.sendJSON(res, 200, {
        success: true,
        message: 'WhatsApp disconnected',
        status: 'disconnected',
      });
    } catch (error) {
      logger.error('Failed to disconnect WhatsApp', { error });
      this.sendJSON(res, 500, {
        success: false,
        error: 'Failed to disconnect',
        message: (error as Error).message,
      });
    }
  }

  /**
   * POST /api/whatsapp/reconnect - Reconnect WhatsApp (re-initiate QR flow)
   */
  private async handleReconnect(_req: IncomingMessage, res: ServerResponse): Promise<void> {
    if (!this.whatsappClient) {
      this.sendJSON(res, 503, { error: 'WhatsApp not enabled' });
      return;
    }

    try {
      // Clear current QR
      this.currentQRData = null;
      this.qrTimestamp = 0;

      // Force reconnect: clears stale creds so Baileys emits a fresh QR
      await this.whatsappClient.forceReconnect();

      this.sendJSON(res, 200, {
        success: true,
        message: 'Reconnection initiated, waiting for QR code',
        status: 'connecting',
      });
    } catch (error) {
      logger.error('Failed to reconnect WhatsApp', { error });
      this.sendJSON(res, 500, {
        success: false,
        error: 'Failed to reconnect',
        message: (error as Error).message,
      });
    }
  }

  /**
   * GET /api/health - Health check endpoint
   */
  private handleHealth(_req: IncomingMessage, res: ServerResponse): void {
    this.sendJSON(res, 200, {
      status: 'ok',
      service: 'woden-gateway',
      timestamp: Date.now(),
      whatsapp: {
        enabled: this.whatsappClient !== null,
        status: this.whatsappClient?.getState() || 'disabled',
      },
      telegram: {
        enabled: this.telegramBot !== null,
        status: this.telegramBot
          ? (this.telegramBot.isRunning() ? 'connected' : 'disconnected')
          : 'disabled',
      },
    });
  }

  /**
   * Send JSON response
   */
  private sendJSON(res: ServerResponse, statusCode: number, data: unknown): void {
    res.writeHead(statusCode, CORS_HEADERS);
    res.end(JSON.stringify(data));
  }
}
