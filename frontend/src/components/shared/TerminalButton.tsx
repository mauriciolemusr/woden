'use client';

import React from 'react';

type ButtonVariant = 'primary' | 'secondary' | 'danger' | 'ghost';
type ButtonSize = 'sm' | 'md' | 'lg';

interface TerminalButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  shortcut?: string;
  loading?: boolean;
  icon?: React.ReactNode;
}

/**
 * TerminalButton - Terminal-styled button with keyboard shortcut indicator
 */
export function TerminalButton({
  children,
  variant = 'primary',
  size = 'md',
  shortcut,
  loading = false,
  icon,
  className = '',
  disabled,
  ...props
}: TerminalButtonProps) {
  return (
    <button
      className={`terminal-button ${variant} ${size} ${loading ? 'loading' : ''} ${className}`}
      disabled={disabled || loading}
      {...props}
    >
      {icon && <span className="button-icon">{icon}</span>}
      <span className="button-content">{children}</span>
      {shortcut && <span className="button-shortcut">[{shortcut}]</span>}
      <style jsx>{`
        .terminal-button {
          display: inline-flex;
          align-items: center;
          justify-content: center;
          gap: 0.5rem;
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-weight: 500;
          border: 1px solid;
          cursor: pointer;
          transition: all 0.15s ease;
          text-transform: uppercase;
          letter-spacing: 0.05em;
        }

        .terminal-button:disabled {
          opacity: 0.5;
          cursor: not-allowed;
        }

        /* Sizes */
        .terminal-button.sm {
          padding: 0.25rem 0.5rem;
          font-size: 0.75rem;
        }

        .terminal-button.md {
          padding: 0.5rem 1rem;
          font-size: 0.8125rem;
        }

        .terminal-button.lg {
          padding: 0.75rem 1.5rem;
          font-size: 0.875rem;
        }

        /* Variants */
        .terminal-button.primary {
          background-color: transparent;
          border-color: var(--terminal-green, #00ff41);
          color: var(--terminal-green, #00ff41);
        }

        .terminal-button.primary:hover:not(:disabled) {
          background-color: var(--terminal-green, #00ff41);
          color: var(--bg-primary, #0a0a0a);
        }

        .terminal-button.secondary {
          background-color: transparent;
          border-color: var(--terminal-amber, #ffb000);
          color: var(--terminal-amber, #ffb000);
        }

        .terminal-button.secondary:hover:not(:disabled) {
          background-color: var(--terminal-amber, #ffb000);
          color: var(--bg-primary, #0a0a0a);
        }

        .terminal-button.danger {
          background-color: transparent;
          border-color: var(--color-loss, #ff3333);
          color: var(--color-loss, #ff3333);
        }

        .terminal-button.danger:hover:not(:disabled) {
          background-color: var(--color-loss, #ff3333);
          color: var(--bg-primary, #0a0a0a);
        }

        .terminal-button.ghost {
          background-color: transparent;
          border-color: var(--border-color, #333333);
          color: var(--text-primary, #e0e0e0);
        }

        .terminal-button.ghost:hover:not(:disabled) {
          border-color: var(--terminal-green, #00ff41);
          color: var(--terminal-green, #00ff41);
        }

        .button-icon {
          display: flex;
          align-items: center;
        }

        .button-shortcut {
          opacity: 0.7;
          font-size: 0.75em;
        }

        .terminal-button.loading .button-content {
          opacity: 0;
        }

        .terminal-button.loading::after {
          content: '';
          position: absolute;
          width: 1rem;
          height: 1rem;
          border: 2px solid currentColor;
          border-top-color: transparent;
          border-radius: 50%;
          animation: spin 0.8s linear infinite;
        }

        @keyframes spin {
          to {
            transform: rotate(360deg);
          }
        }
      `}</style>
    </button>
  );
}

/**
 * ConfirmButton - Green confirm button
 */
export function ConfirmButton({
  children = 'Confirm',
  shortcut = 'Y',
  ...props
}: Omit<TerminalButtonProps, 'variant'>) {
  return (
    <TerminalButton variant="primary" shortcut={shortcut} {...props}>
      {children}
    </TerminalButton>
  );
}

/**
 * RejectButton - Red reject button
 */
export function RejectButton({
  children = 'Reject',
  shortcut = 'N',
  ...props
}: Omit<TerminalButtonProps, 'variant'>) {
  return (
    <TerminalButton variant="danger" shortcut={shortcut} {...props}>
      {children}
    </TerminalButton>
  );
}

export default TerminalButton;
