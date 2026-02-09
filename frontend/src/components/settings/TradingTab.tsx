'use client';

import { useCallback } from 'react';
import { SettingRow } from './SettingRow';
import type { UseSettingsReturn } from '@/hooks/useSettings';

const TRADING_LABELS: Record<string, string> = {
  mode: 'Trading Mode',
  max_position_size_pct: 'Max Position Size %',
  max_daily_loss: 'Max Daily Loss ($)',
  max_drawdown_pct: 'Max Drawdown %',
  max_concurrent_positions: 'Max Concurrent Positions',
  min_confidence_to_propose: 'Min Confidence',
  confirmation_timeout_seconds: 'Approval Timeout (s)',
  max_proposals_per_hour: 'Max Proposals/Hour',
  deduplication_window_minutes: 'Dedup Window (min)',
};

const NUMERIC_TRADING_KEYS = new Set([
  'max_position_size_pct', 'max_daily_loss', 'max_drawdown_pct',
  'max_concurrent_positions', 'min_confidence_to_propose',
  'confirmation_timeout_seconds', 'max_proposals_per_hour',
  'deduplication_window_minutes',
]);

interface TradingTabProps {
  active: boolean;
  settings: UseSettingsReturn;
}

export function TradingTab({ active, settings }: TradingTabProps) {
  const { data, updateSetting } = settings;

  const handleTradingChange = useCallback(
    (key: string, value: unknown) => {
      updateSetting(`trading.${key}`, value);
    },
    [updateSetting],
  );

  if (!active) return null;

  const { config } = data;
  const trading = config?.trading ?? {};

  return (
    <div className="space-y-4 p-3 animate-woden-fadein">
      {/* Environment info */}
      <div>
        <span className="text-xs text-woden-muted uppercase tracking-wider px-1">Environment</span>
        <div className="mt-1.5 space-y-0.5 rounded-lg bg-woden-bg/60 overflow-hidden">
          {config && (
            <>
              <SettingRow label="Environment" value={config.environment} type="readonly" />
              <SettingRow label="Sandbox" value={config.is_sandbox ? 'Yes' : 'No'} type="readonly" />
              <SettingRow label="Broker Status" value={config.broker_status} type="readonly" />
            </>
          )}
        </div>
      </div>

      {/* Trading mode */}
      <div>
        <span className="text-xs text-woden-muted uppercase tracking-wider px-1">Trading Mode</span>
        <div className="mt-1.5 rounded-lg bg-woden-bg/60 overflow-hidden">
          {trading.mode !== undefined && (
            <SettingRow
              label="Mode"
              value={trading.mode as string}
              type="text"
              onChange={(v) => handleTradingChange('mode', v)}
            />
          )}
        </div>
      </div>

      {/* Safety params */}
      <div>
        <span className="text-xs text-woden-muted uppercase tracking-wider px-1">Safety Parameters</span>
        <div className="mt-1.5 space-y-0.5 rounded-lg bg-woden-bg/60 overflow-hidden">
          {Object.entries(trading).map(([key, val]) => {
            if (key === 'mode' || !TRADING_LABELS[key]) return null;
            return (
              <SettingRow
                key={key}
                label={TRADING_LABELS[key]}
                value={val as string | number}
                type={NUMERIC_TRADING_KEYS.has(key) ? 'number' : 'text'}
                onChange={(v) => handleTradingChange(key, v)}
              />
            );
          })}
        </div>
      </div>
    </div>
  );
}

export default TradingTab;
