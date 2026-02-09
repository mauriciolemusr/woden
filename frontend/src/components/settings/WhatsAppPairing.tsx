'use client';

import { QRCodeSVG } from 'qrcode.react';
import { useWhatsAppPairing } from '@/hooks/useWhatsAppPairing';

interface WhatsAppPairingProps {
  active: boolean;
}

export function WhatsAppPairing({ active }: WhatsAppPairingProps) {
  const { status, qrData, qrAscii, expiresIn, error, reconnect, disconnect } = useWhatsAppPairing(active);

  if (!active) return null;

  return (
    <div className="rounded-lg border border-woden-border/40 bg-woden-surface/50 p-3 space-y-3 animate-woden-fadein">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <WhatsAppIcon />
          <span className="text-sm font-medium text-woden-text">WhatsApp Pairing</span>
        </div>
        <StatusBadge status={status} />
      </div>

      {error && (
        <div className="rounded-md border border-woden-loss/30 bg-woden-loss/10 px-3 py-1.5 text-xs text-woden-loss">
          {error}
        </div>
      )}

      {/* Connected */}
      {status === 'connected' && (
        <div className="space-y-2">
          <p className="text-xs text-woden-muted">WhatsApp is connected and ready to send/receive messages.</p>
          <button
            onClick={disconnect}
            className="rounded-md bg-woden-loss/15 px-3 py-1.5 text-xs font-medium text-woden-loss transition-colors hover:bg-woden-loss/25"
          >
            Disconnect
          </button>
        </div>
      )}

      {/* Connecting with QR */}
      {(status === 'connecting' || status === 'disconnected') && qrData && (
        <div className="space-y-3">
          <div className="flex flex-col items-center gap-3 rounded-lg bg-white p-4">
            <QRCodeSVG value={qrData} size={200} level="M" />
          </div>
          <div className="text-center space-y-1">
            <p className="text-xs text-woden-text">Scan with WhatsApp to pair</p>
            <p className="text-[10px] text-woden-muted">
              Open WhatsApp &gt; Settings &gt; Linked Devices &gt; Link a Device
            </p>
            {expiresIn != null && expiresIn > 0 && (
              <p className="text-[10px] text-woden-muted tabular-nums">
                Expires in {Math.ceil(expiresIn / 1000)}s
              </p>
            )}
          </div>
        </div>
      )}

      {/* Connecting, no QR yet */}
      {status === 'connecting' && !qrData && (
        <div className="flex items-center gap-2 py-2">
          <Spinner />
          <span className="text-xs text-woden-muted">Waiting for QR code...</span>
        </div>
      )}

      {/* Disconnected, no QR */}
      {status === 'disconnected' && !qrData && (
        <div className="space-y-2">
          <p className="text-xs text-woden-muted">WhatsApp is not connected.</p>
          <button
            onClick={reconnect}
            className="rounded-md bg-woden-accent/15 px-3 py-1.5 text-xs font-medium text-woden-accent transition-colors hover:bg-woden-accent/25"
          >
            Connect
          </button>
        </div>
      )}

      {/* Disabled */}
      {status === 'disabled' && (
        <p className="text-xs text-woden-muted">
          WhatsApp integration is not enabled. Set WHATSAPP_ENABLED=true in your environment.
        </p>
      )}

      {/* Unknown / loading */}
      {status === 'unknown' && !error && (
        <div className="flex items-center gap-2 py-2">
          <Spinner />
          <span className="text-xs text-woden-muted">Checking connection...</span>
        </div>
      )}

      {/* ASCII fallback for terminals without canvas */}
      {qrAscii && !qrData && (
        <pre className="overflow-x-auto rounded bg-woden-bg p-2 text-[6px] leading-[7px] text-woden-text font-mono">
          {qrAscii}
        </pre>
      )}
    </div>
  );
}

function StatusBadge({ status }: { status: string }) {
  const config: Record<string, { label: string; className: string }> = {
    connected: { label: 'Connected', className: 'bg-emerald-500/15 text-emerald-400 ring-emerald-500/20' },
    connecting: { label: 'Connecting', className: 'bg-amber-500/15 text-amber-400 ring-amber-500/20' },
    disconnected: { label: 'Disconnected', className: 'bg-zinc-500/15 text-zinc-400 ring-zinc-500/20' },
    disabled: { label: 'Disabled', className: 'bg-zinc-500/15 text-zinc-500 ring-zinc-500/20' },
    unknown: { label: 'Unknown', className: 'bg-zinc-500/15 text-zinc-500 ring-zinc-500/20' },
  };
  const { label, className } = config[status] ?? config.unknown;

  return (
    <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-[10px] font-medium ring-1 ring-inset ${className}`}>
      {label}
    </span>
  );
}

function Spinner() {
  return (
    <svg className="h-3.5 w-3.5 animate-spin text-woden-muted" viewBox="0 0 24 24" fill="none">
      <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
      <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
    </svg>
  );
}

function WhatsAppIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor" className="text-emerald-500">
      <path d="M17.472 14.382c-.297-.149-1.758-.867-2.03-.967-.273-.099-.471-.148-.67.15-.197.297-.767.966-.94 1.164-.173.199-.347.223-.644.075-.297-.15-1.255-.463-2.39-1.475-.883-.788-1.48-1.761-1.653-2.059-.173-.297-.018-.458.13-.606.134-.133.298-.347.446-.52.149-.174.198-.298.298-.497.099-.198.05-.371-.025-.52-.075-.149-.669-1.612-.916-2.207-.242-.579-.487-.5-.669-.51-.173-.008-.371-.01-.57-.01-.198 0-.52.074-.792.372-.272.297-1.04 1.016-1.04 2.479 0 1.462 1.065 2.875 1.213 3.074.149.198 2.096 3.2 5.077 4.487.709.306 1.262.489 1.694.625.712.227 1.36.195 1.871.118.571-.085 1.758-.719 2.006-1.413.248-.694.248-1.289.173-1.413-.074-.124-.272-.198-.57-.347m-5.421 7.403h-.004a9.87 9.87 0 01-5.031-1.378l-.361-.214-3.741.982.998-3.648-.235-.374a9.86 9.86 0 01-1.51-5.26c.001-5.45 4.436-9.884 9.888-9.884 2.64 0 5.122 1.03 6.988 2.898a9.825 9.825 0 012.893 6.994c-.003 5.45-4.437 9.884-9.885 9.884m8.413-18.297A11.815 11.815 0 0012.05 0C5.495 0 .16 5.335.157 11.892c0 2.096.547 4.142 1.588 5.945L.057 24l6.305-1.654a11.882 11.882 0 005.683 1.448h.005c6.554 0 11.89-5.335 11.893-11.893a11.821 11.821 0 00-3.48-8.413z" />
    </svg>
  );
}

export default WhatsAppPairing;
