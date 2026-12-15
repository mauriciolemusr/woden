/**
 * HTTP API Server for Woden Gateway
 *
 * Provides REST API endpoints for gateway status and Telegram messaging.
 * Runs alongside the WebSocket server.
 */

import { createServer, IncomingMessage, ServerResponse } from 'http';
import { logger } from './index.js';
import type { TelegramBot } from './telegram/bot.js';

// CORS headers for frontend access
const CORS_HEADERS = {
  'Access-Control-Allow-Origin': '*',
  'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
  'Access-Control-Allow-Headers': 'Content-Type, Authorization',
  'Content-Type': 'application/json',
};

interface APIServerConfig {
  port: number;
  telegramBot?: TelegramBot | null;
}

export class APIServer {
  private port: number;
  private server: ReturnType<typeof createServer> | null = null;
  private telegramBot: TelegramBot | null = null;

  constructor(config: APIServerConfig) {
    this.port = config.port;
    this.telegramBot = config.telegramBot ?? null;
  }

  /**
   * Update the Telegram bot reference (set after bot is created)
   */
  setTelegramBot(bot: TelegramBot | null): void {
    this.telegramBot = bot;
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
    if (url === '/api/telegram/send' && method === 'POST') {
      this.handleTelegramSend(req, res);
    } else if (url === '/api/telegram/proposal' && method === 'POST') {
      this.handleTelegramProposal(req, res);
    } else if (url === '/api/health' && method === 'GET') {
      this.handleHealth(req, res);
    } else {
      this.sendJSON(res, 404, { error: 'Not found', path: url });
    }
  }

  /**
   * POST /api/telegram/send - Send a Telegram message via HTTP
   */
  private async handleTelegramSend(req: IncomingMessage, res: ServerResponse): Promise<void> {
    if (!this.telegramBot) {
      this.sendJSON(res, 503, { error: 'Telegram not enabled' });
      return;
    }
    if (!this.telegramBot.isRunning()) {
      this.sendJSON(res, 503, { error: 'Telegram bot not running' });
      return;
    }

    let body = '';
    req.on('data', (chunk) => { body += chunk; });
    req.on('end', async () => {
      try {
        const { chatId, message } = JSON.parse(body);
        if (!chatId || !message) {
          this.sendJSON(res, 400, { error: 'chatId and message are required' });
          return;
        }
        await this.telegramBot!.sendMessage(parseInt(chatId, 10), message);
        this.sendJSON(res, 200, { status: 'sent', recipient: chatId });
      } catch (error) {
        logger.error('Failed to send Telegram message via API', { error });
        this.sendJSON(res, 500, { error: (error as Error).message });
      }
    });
  }

  /**
   * POST /api/telegram/proposal - Send a trade proposal with CONFIRM/REJECT buttons
   */
  private async handleTelegramProposal(req: IncomingMessage, res: ServerResponse): Promise<void> {
    if (!this.telegramBot) {
      this.sendJSON(res, 503, { error: 'Telegram not enabled' });
      return;
    }
    if (!this.telegramBot.isRunning()) {
      this.sendJSON(res, 503, { error: 'Telegram bot not running' });
      return;
    }

    let body = '';
    req.on('data', (chunk) => { body += chunk; });
    req.on('end', async () => {
      try {
        const { chatId, message, proposalId } = JSON.parse(body);
        if (!chatId || !message || !proposalId) {
          this.sendJSON(res, 400, { error: 'chatId, message, and proposalId are required' });
          return;
        }
        await this.telegramBot!.sendProposalMessage(parseInt(chatId, 10), message, proposalId);
        this.sendJSON(res, 200, { status: 'sent', recipient: chatId, proposalId });
      } catch (error) {
        logger.error('Failed to send Telegram proposal via API', { error });
        this.sendJSON(res, 500, { error: (error as Error).message });
      }
    });
  }

  /**
   * GET /api/health - Health check endpoint
   */
  private handleHealth(_req: IncomingMessage, res: ServerResponse): void {
    this.sendJSON(res, 200, {
      status: 'ok',
      service: 'woden-gateway',
      timestamp: Date.now(),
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
