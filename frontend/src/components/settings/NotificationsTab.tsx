'use client';

import { SettingRow } from './SettingRow';
import type { UseSettingsReturn } from '@/hooks/useSettings';

interface NotificationsTabProps {
  active: boolean;
  settings: UseSettingsReturn;
}

export function NotificationsTab({ active, settings }: NotificationsTabProps) {
  const { data, updateNotification } = settings;

  if (!active) return null;

  const notifications = data.notifications;

  if (!notifications) {
    return (
      <div className="p-3 animate-woden-fadein">
        <p className="text-sm text-woden-muted">Unable to load notification preferences.</p>
      </div>
    );
  }

  return (
    <div className="space-y-4 p-3 animate-woden-fadein">
      {/* Channel toggles */}
      <div>
        <span className="text-xs text-woden-muted uppercase tracking-wider px-1">Channels</span>
        <div className="mt-1.5 space-y-0.5 rounded-lg bg-woden-bg/60 overflow-hidden">
          <SettingRow
            label="WhatsApp"
            value={notifications.whatsapp_enabled}
            type="boolean"
            onChange={(v) => updateNotification('whatsapp_enabled', v)}
          />
        </div>
      </div>

      {/* Quiet hours */}
      <div>
        <span className="text-xs text-woden-muted uppercase tracking-wider px-1">Quiet Hours</span>
        <div className="mt-1.5 space-y-0.5 rounded-lg bg-woden-bg/60 overflow-hidden">
          <SettingRow
            label="Enable Quiet Hours"
            value={notifications.quiet_hours_enabled}
            type="boolean"
            onChange={(v) => updateNotification('quiet_hours_enabled', v)}
          />
          {notifications.quiet_hours_enabled && (
            <>
              <SettingRow
                label="Start"
                value={notifications.quiet_hours_start ?? '22:00'}
                type="text"
                onChange={(v) => updateNotification('quiet_hours_start', v)}
              />
              <SettingRow
                label="End"
                value={notifications.quiet_hours_end ?? '08:00'}
                type="text"
                onChange={(v) => updateNotification('quiet_hours_end', v)}
              />
            </>
          )}
        </div>
      </div>

      {/* Notification types */}
      <div>
        <span className="text-xs text-woden-muted uppercase tracking-wider px-1">Event Types</span>
        <div className="mt-1.5 space-y-0.5 rounded-lg bg-woden-bg/60 overflow-hidden">
          <SettingRow
            label="Trade Proposals"
            value={notifications.notify_proposals}
            type="boolean"
            onChange={(v) => updateNotification('notify_proposals', v)}
          />
          <SettingRow
            label="Order Fills"
            value={notifications.notify_fills}
            type="boolean"
            onChange={(v) => updateNotification('notify_fills', v)}
          />
          <SettingRow
            label="Stop Triggers"
            value={notifications.notify_stop_triggers}
            type="boolean"
            onChange={(v) => updateNotification('notify_stop_triggers', v)}
          />
          <SettingRow
            label="Daily Summary"
            value={notifications.notify_daily_summary}
            type="boolean"
            onChange={(v) => updateNotification('notify_daily_summary', v)}
          />
        </div>
      </div>
    </div>
  );
}

export default NotificationsTab;
