'use client';

import React from 'react';
import { TerminalPanel } from '@/components/shared/TerminalPanel';
import { TerminalText } from '@/components/shared/TerminalText';
import { useSystemStore } from '@/stores/systemStore';

interface ActivityItem {
  id: string;
  type: 'analysis' | 'proposal' | 'trade' | 'evolution' | 'system';
  message: string;
  timestamp: string;
}

interface QueuedTask {
  id: string;
  description: string;
  priority: 'high' | 'normal' | 'low';
  status: 'pending' | 'running';
}

/**
 * WodenStatus - Shows current task, queue, and activity feed
 * Displays what Woden is currently doing and recent activity
 */
export function WodenStatus() {
  const tradingMode = useSystemStore((state) => state.tradingMode);
  const alerts = useSystemStore((state) => state.alerts);

  // Mock current task - in production this would come from a dedicated store
  const currentTask: string | null = 'Monitoring market conditions';

  // Mock queued tasks
  const queuedTasks: QueuedTask[] = [
    { id: '1', description: 'Analyze watchlist opportunities', priority: 'normal', status: 'pending' },
    { id: '2', description: 'Check stop-loss triggers', priority: 'high', status: 'pending' },
  ];

  // Mock activity feed - in production this would aggregate from various stores
  const activityFeed: ActivityItem[] = [
    { id: '1', type: 'system', message: 'System initialized', timestamp: new Date().toISOString() },
    { id: '2', type: 'analysis', message: 'Scanning market for opportunities', timestamp: new Date(Date.now() - 60000).toISOString() },
    { id: '3', type: 'system', message: 'Connected to broker', timestamp: new Date(Date.now() - 120000).toISOString() },
  ];

  const getTypeColor = (type: ActivityItem['type']): 'green' | 'amber' | 'profit' | 'warning' | 'default' => {
    switch (type) {
      case 'analysis':
        return 'amber';
      case 'proposal':
        return 'green';
      case 'trade':
        return 'profit';
      case 'evolution':
        return 'warning';
      case 'system':
      default:
        return 'default';
    }
  };

  const getTypeLabel = (type: ActivityItem['type']): string => {
    switch (type) {
      case 'analysis':
        return 'ANL';
      case 'proposal':
        return 'PRP';
      case 'trade':
        return 'TRD';
      case 'evolution':
        return 'EVO';
      case 'system':
      default:
        return 'SYS';
    }
  };

  const formatTime = (timestamp: string): string => {
    const date = new Date(timestamp);
    return date.toLocaleTimeString('en-US', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });
  };

  const getPriorityColor = (priority: QueuedTask['priority']): 'loss' | 'amber' | 'dim' => {
    switch (priority) {
      case 'high':
        return 'loss';
      case 'normal':
        return 'amber';
      case 'low':
      default:
        return 'dim';
    }
  };

  return (
    <div className="woden-status">
      {/* Current Task */}
      <TerminalPanel title="CURRENT TASK">
        <div className="current-task">
          {currentTask ? (
            <>
              <div className="task-indicator">
                <span className="pulse-dot" />
                <TerminalText variant="green">{currentTask}</TerminalText>
              </div>
              <div className="task-mode">
                <TerminalText dim>Mode:</TerminalText>
                <TerminalText variant="amber">{tradingMode}</TerminalText>
              </div>
            </>
          ) : (
            <TerminalText dim>IDLE - No active task</TerminalText>
          )}
        </div>
      </TerminalPanel>

      {/* Task Queue */}
      <TerminalPanel title="TASK QUEUE">
        <div className="task-queue">
          {queuedTasks.length === 0 ? (
            <TerminalText dim>Queue empty</TerminalText>
          ) : (
            queuedTasks.map((task, index) => (
              <div key={task.id} className="queue-item">
                <TerminalText dim>{index + 1}.</TerminalText>
                <TerminalText variant={getPriorityColor(task.priority)} className="priority-badge">
                  [{task.priority.toUpperCase().slice(0, 1)}]
                </TerminalText>
                <TerminalText className="task-desc">{task.description}</TerminalText>
              </div>
            ))
          )}
        </div>
      </TerminalPanel>

      {/* Activity Feed */}
      <TerminalPanel title="ACTIVITY FEED">
        <div className="activity-feed">
          {activityFeed.length === 0 ? (
            <TerminalText dim>No recent activity</TerminalText>
          ) : (
            activityFeed.map((item) => (
              <div key={item.id} className="activity-item">
                <TerminalText dim className="activity-time">
                  {formatTime(item.timestamp)}
                </TerminalText>
                <TerminalText variant={getTypeColor(item.type)} className="activity-type">
                  [{getTypeLabel(item.type)}]
                </TerminalText>
                <TerminalText className="activity-msg">{item.message}</TerminalText>
              </div>
            ))
          )}
        </div>
      </TerminalPanel>

      {/* Alerts (if any) */}
      {alerts.length > 0 && (
        <TerminalPanel title="ALERTS">
          <div className="alerts-list">
            {alerts.slice(0, 5).map((alert) => (
              <div key={alert.id} className="alert-item">
                <TerminalText
                  variant={alert.level === 'error' ? 'loss' : alert.level === 'warning' ? 'warning' : 'default'}
                >
                  [{alert.level.toUpperCase()}] {alert.message}
                </TerminalText>
              </div>
            ))}
          </div>
        </TerminalPanel>
      )}

      <style jsx>{`
        .woden-status {
          display: flex;
          flex-direction: column;
          gap: 1rem;
        }

        .current-task {
          display: flex;
          flex-direction: column;
          gap: 0.5rem;
        }

        .task-indicator {
          display: flex;
          align-items: center;
          gap: 0.5rem;
        }

        .pulse-dot {
          width: 8px;
          height: 8px;
          border-radius: 50%;
          background-color: var(--terminal-green, #00ff41);
          box-shadow: 0 0 6px var(--terminal-green, #00ff41);
          animation: pulse 2s infinite;
        }

        @keyframes pulse {
          0%, 100% { opacity: 1; }
          50% { opacity: 0.5; }
        }

        .task-mode {
          display: flex;
          gap: 0.5rem;
          padding-left: 1rem;
        }

        .task-queue {
          display: flex;
          flex-direction: column;
          gap: 0.375rem;
        }

        .queue-item {
          display: flex;
          align-items: center;
          gap: 0.5rem;
          font-size: 0.8125rem;
        }

        :global(.queue-item .priority-badge) {
          font-size: 0.75rem;
          min-width: 24px;
        }

        :global(.queue-item .task-desc) {
          flex: 1;
          overflow: hidden;
          text-overflow: ellipsis;
          white-space: nowrap;
        }

        .activity-feed {
          display: flex;
          flex-direction: column;
          gap: 0.25rem;
          max-height: 200px;
          overflow-y: auto;
        }

        .activity-item {
          display: flex;
          align-items: flex-start;
          gap: 0.5rem;
          font-size: 0.8125rem;
          padding: 0.125rem 0;
        }

        :global(.activity-item .activity-time) {
          flex-shrink: 0;
          font-size: 0.75rem;
        }

        :global(.activity-item .activity-type) {
          flex-shrink: 0;
          font-size: 0.75rem;
          min-width: 36px;
        }

        :global(.activity-item .activity-msg) {
          flex: 1;
          word-break: break-word;
        }

        .alerts-list {
          display: flex;
          flex-direction: column;
          gap: 0.375rem;
        }

        .alert-item {
          font-size: 0.8125rem;
          padding: 0.25rem 0;
          border-left: 2px solid var(--terminal-amber, #ffb000);
          padding-left: 0.5rem;
        }
      `}</style>
    </div>
  );
}

export default WodenStatus;
