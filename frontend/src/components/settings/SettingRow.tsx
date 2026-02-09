'use client';

import { SettingToggle } from './SettingToggle';
import { SettingInput } from './SettingInput';

interface SettingRowProps {
  label: string;
  value: unknown;
  type?: 'text' | 'number' | 'boolean' | 'readonly';
  sensitive?: boolean;
  restartRequired?: boolean;
  onChange?: (value: unknown) => void;
}

function LockIcon() {
  return (
    <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="text-woden-muted">
      <rect width="18" height="11" x="3" y="11" rx="2" ry="2" />
      <path d="M7 11V7a5 5 0 0 1 10 0v4" />
    </svg>
  );
}

export function SettingRow({ label, value, type = 'text', sensitive, restartRequired, onChange }: SettingRowProps) {
  const isReadOnly = type === 'readonly' || sensitive || !onChange;
  const displayValue = String(value ?? '');

  return (
    <div className="flex items-center justify-between gap-3 px-3 py-2">
      <div className="flex min-w-0 items-center gap-2">
        {(sensitive || isReadOnly) && <LockIcon />}
        <span className="truncate text-sm text-woden-text/80">{label}</span>
        {restartRequired && (
          <span className="shrink-0 rounded-full bg-yellow-500/15 px-2 py-0.5 text-[10px] font-medium text-yellow-400">
            Restart
          </span>
        )}
      </div>

      <div className="shrink-0">
        {type === 'boolean' && !isReadOnly ? (
          <SettingToggle
            checked={Boolean(value)}
            onChange={(v) => onChange?.(v)}
          />
        ) : isReadOnly ? (
          <span className="text-sm text-woden-muted">{displayValue}</span>
        ) : type === 'number' ? (
          <SettingInput
            value={displayValue}
            type="number"
            onSave={(v) => onChange?.(Number(v))}
          />
        ) : (
          <SettingInput
            value={displayValue}
            onSave={(v) => onChange?.(v)}
          />
        )}
      </div>
    </div>
  );
}

export default SettingRow;
