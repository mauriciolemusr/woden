/**
 * WhatsApp QR Authentication Handler
 *
 * Displays QR codes in the terminal for WhatsApp authentication.
 * Users scan the QR code with their WhatsApp mobile app to link the session.
 * Also provides QR data for web UI display via the API server.
 */

import qrcode from 'qrcode-terminal';
import { EventEmitter } from 'events';
import { logger } from '../index.js';

// QR display configuration
const QR_SMALL_MODE = true;
const QR_DISPLAY_TIMEOUT_MS = 120000; // 2 minutes

// Event types for QR handler
export interface QRAuthEvents {
  'qr': (qrData: string) => void;
  'qr:expired': () => void;
  'qr:cleared': () => void;
}

export class QRAuthHandler extends EventEmitter {
  private currentQR: string | null = null;
  private displayTimeout: NodeJS.Timeout | null = null;
  private qrCount: number = 0;
  private qrTimestamp: number = 0;

  /**
   * Display QR code in terminal
   */
  displayQR(qrData: string): void {
    this.currentQR = qrData;
    this.qrCount++;
    this.qrTimestamp = Date.now();

    // Clear any existing timeout
    this.clearTimeout();

    // Emit QR event for API server
    this.emit('qr', qrData);

    // Log QR generation
    logger.info('Displaying WhatsApp QR code', { attempt: this.qrCount });

    // Print header
    console.log('\n');
    console.log('╔══════════════════════════════════════════════════════════════╗');
    console.log('║                    WHATSAPP QR AUTHENTICATION                 ║');
    console.log('╠══════════════════════════════════════════════════════════════╣');
    console.log('║  Scan this QR code with your WhatsApp mobile app:            ║');
    console.log('║  WhatsApp > Settings > Linked Devices > Link a Device        ║');
    console.log('╚══════════════════════════════════════════════════════════════╝');
    console.log('\n');

    // Generate and display QR code
    qrcode.generate(qrData, { small: QR_SMALL_MODE }, (qrAscii) => {
      console.log(qrAscii);
      console.log('\n');
      console.log('QR code expires in 2 minutes. If scanning fails, wait for a new one.');
      console.log('\n');
    });

    // Set timeout for QR expiry
    this.displayTimeout = setTimeout(() => {
      this.onQRExpired();
    }, QR_DISPLAY_TIMEOUT_MS);
  }

  /**
   * Handle QR code expiration
   */
  private onQRExpired(): void {
    logger.info('QR code expired, waiting for new QR');
    console.log('\n');
    console.log('╔══════════════════════════════════════════════════════════════╗');
    console.log('║             QR CODE EXPIRED - Waiting for new QR...          ║');
    console.log('╚══════════════════════════════════════════════════════════════╝');
    console.log('\n');
    this.currentQR = null;
    this.qrTimestamp = 0;

    // Emit expiry event for API server
    this.emit('qr:expired');
  }

  /**
   * Clear timeout and current QR
   */
  private clearTimeout(): void {
    if (this.displayTimeout) {
      clearTimeout(this.displayTimeout);
      this.displayTimeout = null;
    }
  }

  /**
   * Clear QR display (on successful connection)
   */
  clear(): void {
    this.clearTimeout();

    if (this.currentQR) {
      console.log('\n');
      console.log('╔══════════════════════════════════════════════════════════════╗');
      console.log('║             WHATSAPP CONNECTED SUCCESSFULLY                  ║');
      console.log('╚══════════════════════════════════════════════════════════════╝');
      console.log('\n');
      logger.info('QR authentication successful');
    }

    this.currentQR = null;
    this.qrCount = 0;
    this.qrTimestamp = 0;

    // Emit cleared event for API server
    this.emit('qr:cleared');
  }

  /**
   * Check if QR is currently displayed
   */
  isDisplaying(): boolean {
    return this.currentQR !== null;
  }

  /**
   * Get current QR data (for forwarding to web UI if needed)
   */
  getCurrentQR(): string | null {
    return this.currentQR;
  }

  /**
   * Get number of QR codes generated this session
   */
  getQRCount(): number {
    return this.qrCount;
  }

  /**
   * Get QR generation timestamp
   */
  getQRTimestamp(): number {
    return this.qrTimestamp;
  }
}

/**
 * Generate QR code as string for embedding in web UI
 */
export async function generateQRString(qrData: string): Promise<string> {
  return new Promise((resolve) => {
    qrcode.generate(qrData, { small: true }, (qrAscii) => {
      resolve(qrAscii);
    });
  });
}

/**
 * Format connection instructions for display
 */
export function getConnectionInstructions(): string {
  return [
    'To connect WhatsApp:',
    '',
    '1. Open WhatsApp on your phone',
    '2. Go to Settings > Linked Devices',
    '3. Tap "Link a Device"',
    '4. Scan the QR code displayed in the terminal',
    '',
    'Note: Keep WhatsApp open on your phone during first connection.',
    'The session will persist after initial setup.'
  ].join('\n');
}

/**
 * Format session status for display
 */
export function formatSessionStatus(connected: boolean, phoneNumber?: string): string {
  if (connected) {
    return [
      'WhatsApp Status: CONNECTED',
      phoneNumber ? `Phone: ${phoneNumber}` : '',
      '',
      'Session is active and receiving messages.'
    ].filter(Boolean).join('\n');
  }

  return [
    'WhatsApp Status: DISCONNECTED',
    '',
    'Waiting for QR code scan or session restoration...'
  ].join('\n');
}
