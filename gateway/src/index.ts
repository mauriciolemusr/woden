/**
 * Woden Messaging Gateway
 *
 * Entry point for the TypeScript messaging gateway that handles
 * WhatsApp, Discord, and Telegram integrations.
 */

import { config } from 'dotenv';
import { createLogger, format, transports } from 'winston';
import { WebSocketServer } from './server.js';
import { WhatsAppClient } from './whatsapp/client.js';
import { DiscordBot } from './discord/bot.js';
import { TelegramBot } from './telegram/bot.js';
import { APIServer } from './api.js';

// Load environment variables
config();

// Configure logger
export const logger = createLogger({
  level: process.env.LOG_LEVEL || 'info',
  format: format.combine(
    format.timestamp({ format: 'YYYY-MM-DD HH:mm:ss' }),
    format.errors({ stack: true }),
    format.printf(({ level, message, timestamp, ...meta }) => {
      const metaStr = Object.keys(meta).length ? ` ${JSON.stringify(meta)}` : '';
      return `${timestamp} [${level.toUpperCase()}] ${message}${metaStr}`;
    })
  ),
  transports: [
    new transports.Console({
      format: format.combine(
        format.colorize(),
        format.printf(({ level, message, timestamp, ...meta }) => {
          const metaStr = Object.keys(meta).length ? ` ${JSON.stringify(meta)}` : '';
          return `${timestamp} [${level}] ${message}${metaStr}`;
        })
      )
    })
  ]
});

// Environment configuration
interface GatewayConfig {
  wsPort: number;
  apiPort: number;
  backendUrl: string;
  whatsapp: {
    enabled: boolean;
    allowlist: string[];
    sessionPath: string;
  };
  discord: {
    enabled: boolean;
    token: string;
    allowedChannels: string[];
    allowedUsers: string[];
  };
  telegram: {
    enabled: boolean;
    token: string;
    allowedUsers: string[];
  };
}

/**
 * Build WhatsApp allowlist from env vars.
 * WHATSAPP_OWNER_PHONE is the primary (single-user) variable.
 * WHATSAPP_ALLOWLIST is a comma-separated fallback for multiple numbers.
 */
function buildWhatsAppAllowlist(): string[] {
  const ownerPhone = process.env.WHATSAPP_OWNER_PHONE;
  const allowlist = (process.env.WHATSAPP_ALLOWLIST || '').split(',').filter(Boolean);

  if (ownerPhone) {
    // Owner phone takes priority, add to front if not already present
    const normalized = ownerPhone.replace(/[^\d+]/g, '');
    if (!allowlist.includes(normalized) && !allowlist.includes(ownerPhone)) {
      allowlist.unshift(ownerPhone);
    }
  }

  if (allowlist.length === 0) {
    logger.warn('No WHATSAPP_OWNER_PHONE or WHATSAPP_ALLOWLIST set — all senders will be accepted');
  }

  return allowlist;
}

function loadConfig(): GatewayConfig {
  return {
    wsPort: parseInt(process.env.GATEWAY_WS_PORT || '18789', 10),
    apiPort: parseInt(process.env.GATEWAY_API_PORT || '18790', 10),
    backendUrl: process.env.BACKEND_URL || 'ws://localhost:8765',
    whatsapp: {
      enabled: process.env.WHATSAPP_ENABLED === 'true',
      allowlist: buildWhatsAppAllowlist(),
      sessionPath: process.env.WHATSAPP_SESSION_PATH || './data/whatsapp-session'
    },
    discord: {
      enabled: process.env.DISCORD_ENABLED === 'true',
      token: process.env.DISCORD_TOKEN || '',
      allowedChannels: (process.env.DISCORD_CHANNELS || '').split(',').filter(Boolean),
      allowedUsers: (process.env.DISCORD_USERS || '').split(',').filter(Boolean)
    },
    telegram: {
      enabled: process.env.TELEGRAM_ENABLED === 'true',
      token: process.env.TELEGRAM_TOKEN || '',
      allowedUsers: (process.env.TELEGRAM_USERS || '').split(',').filter(Boolean)
    }
  };
}

class Gateway {
  private config: GatewayConfig;
  private wsServer: WebSocketServer | null = null;
  private apiServer: APIServer | null = null;
  private whatsappClient: WhatsAppClient | null = null;
  private discordBot: DiscordBot | null = null;
  private telegramBot: TelegramBot | null = null;
  private shutdownInProgress = false;

  constructor(config: GatewayConfig) {
    this.config = config;
  }

  async start(): Promise<void> {
    logger.info('Starting Woden Messaging Gateway...');

    try {
      // Start WebSocket server first
      this.wsServer = new WebSocketServer(this.config.wsPort, this.config.backendUrl);
      await this.wsServer.start();
      logger.info(`WebSocket server started on port ${this.config.wsPort}`);

      // Start API server for HTTP endpoints (QR code, status)
      this.apiServer = new APIServer({
        port: this.config.apiPort,
        whatsappClient: null, // Will be set after WhatsApp client is created
      });
      await this.apiServer.start();
      logger.info(`HTTP API server started on port ${this.config.apiPort}`);

      // Start WhatsApp client if enabled
      if (this.config.whatsapp.enabled) {
        this.whatsappClient = new WhatsAppClient(
          this.config.whatsapp.sessionPath,
          this.config.whatsapp.allowlist,
          this.wsServer
        );

        // Wire up API server to receive QR updates
        this.apiServer.setWhatsAppClient(this.whatsappClient);
        const qrHandler = this.whatsappClient.getQRHandler();
        qrHandler.on('qr', (qrData: string) => {
          this.apiServer?.updateQRData(qrData);
        });
        qrHandler.on('qr:expired', () => {
          this.apiServer?.updateQRData(null);
        });
        qrHandler.on('qr:cleared', () => {
          this.apiServer?.updateQRData(null);
        });

        await this.whatsappClient.connect();
        logger.info('WhatsApp client initialized');
      }

      // Start Discord bot if enabled
      if (this.config.discord.enabled) {
        if (!this.config.discord.token) {
          logger.warn('Discord enabled but no token provided');
        } else {
          this.discordBot = new DiscordBot(
            this.config.discord.token,
            this.config.discord.allowedChannels,
            this.config.discord.allowedUsers,
            this.wsServer
          );
          await this.discordBot.connect();
          logger.info('Discord bot connected');
        }
      }

      // Start Telegram bot if enabled
      if (this.config.telegram.enabled) {
        if (!this.config.telegram.token) {
          logger.warn('Telegram enabled but no token provided');
        } else {
          this.telegramBot = new TelegramBot(
            this.config.telegram.token,
            this.config.telegram.allowedUsers,
            this.wsServer
          );
          await this.telegramBot.start();
          logger.info('Telegram bot started');

          // Wire Telegram bot into API server for health reporting
          this.apiServer?.setTelegramBot(this.telegramBot);
        }
      }

      logger.info('Gateway started successfully');
      this.logStatus();

    } catch (error) {
      logger.error('Failed to start gateway', { error });
      await this.shutdown();
      process.exit(1);
    }
  }

  private logStatus(): void {
    const status = {
      wsServer: this.wsServer ? 'running' : 'stopped',
      apiServer: this.apiServer ? 'running' : 'stopped',
      whatsapp: this.whatsappClient ? 'connected' : 'disabled',
      discord: this.discordBot ? 'connected' : 'disabled',
      telegram: this.telegramBot ? 'running' : 'disabled'
    };
    logger.info('Gateway status', status);
  }

  async shutdown(): Promise<void> {
    if (this.shutdownInProgress) return;
    this.shutdownInProgress = true;

    logger.info('Shutting down gateway...');

    // Shutdown in reverse order
    if (this.telegramBot) {
      try {
        await this.telegramBot.stop();
        logger.info('Telegram bot stopped');
      } catch (error) {
        logger.error('Error stopping Telegram bot', { error });
      }
    }

    if (this.discordBot) {
      try {
        await this.discordBot.disconnect();
        logger.info('Discord bot disconnected');
      } catch (error) {
        logger.error('Error disconnecting Discord bot', { error });
      }
    }

    if (this.whatsappClient) {
      try {
        await this.whatsappClient.disconnect();
        logger.info('WhatsApp client disconnected');
      } catch (error) {
        logger.error('Error disconnecting WhatsApp client', { error });
      }
    }

    if (this.apiServer) {
      try {
        await this.apiServer.stop();
        logger.info('HTTP API server stopped');
      } catch (error) {
        logger.error('Error stopping HTTP API server', { error });
      }
    }

    if (this.wsServer) {
      try {
        await this.wsServer.stop();
        logger.info('WebSocket server stopped');
      } catch (error) {
        logger.error('Error stopping WebSocket server', { error });
      }
    }

    logger.info('Gateway shutdown complete');
  }
}

// Main entry point
async function main(): Promise<void> {
  const gatewayConfig = loadConfig();
  const gateway = new Gateway(gatewayConfig);

  // Handle shutdown signals
  const handleShutdown = async (signal: string): Promise<void> => {
    logger.info(`Received ${signal}, initiating shutdown...`);
    await gateway.shutdown();
    process.exit(0);
  };

  process.on('SIGINT', () => handleShutdown('SIGINT'));
  process.on('SIGTERM', () => handleShutdown('SIGTERM'));

  // Handle uncaught errors
  process.on('uncaughtException', (error) => {
    logger.error('Uncaught exception', { error });
    handleShutdown('uncaughtException');
  });

  process.on('unhandledRejection', (reason, promise) => {
    logger.error('Unhandled rejection', { reason, promise });
  });

  await gateway.start();
}

main().catch((error) => {
  logger.error('Fatal error', { error });
  process.exit(1);
});
