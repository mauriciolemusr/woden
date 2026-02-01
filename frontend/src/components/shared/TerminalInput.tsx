'use client';

import React, { forwardRef } from 'react';

interface TerminalInputProps extends React.InputHTMLAttributes<HTMLInputElement> {
  label?: string;
  error?: string;
  hint?: string;
}

/**
 * TerminalInput - Terminal-styled input field
 */
export const TerminalInput = forwardRef<HTMLInputElement, TerminalInputProps>(
  function TerminalInput({ label, error, hint, className = '', ...props }, ref) {
    const id = props.id || props.name || `input-${Math.random().toString(36).substr(2, 9)}`;

    return (
      <div className={`terminal-input-wrapper ${className}`}>
        {label && (
          <label htmlFor={id} className="terminal-input-label">
            {label}
          </label>
        )}
        <input
          ref={ref}
          id={id}
          className={`terminal-input ${error ? 'has-error' : ''}`}
          {...props}
        />
        {hint && !error && <span className="terminal-input-hint">{hint}</span>}
        {error && <span className="terminal-input-error">{error}</span>}
        <style jsx>{`
          .terminal-input-wrapper {
            display: flex;
            flex-direction: column;
            gap: 0.25rem;
          }

          .terminal-input-label {
            font-family: var(--font-mono, 'Fira Code', monospace);
            font-size: 0.75rem;
            font-weight: 600;
            color: var(--terminal-amber, #ffb000);
            text-transform: uppercase;
            letter-spacing: 0.05em;
          }

          .terminal-input {
            background-color: var(--bg-secondary, #111111);
            border: 1px solid var(--border-color, #333333);
            color: var(--text-primary, #e0e0e0);
            font-family: var(--font-mono, 'Fira Code', monospace);
            font-size: 0.875rem;
            padding: 0.5rem 0.75rem;
            outline: none;
            transition: border-color 0.15s ease;
          }

          .terminal-input:focus {
            border-color: var(--terminal-green, #00ff41);
          }

          .terminal-input::placeholder {
            color: var(--text-dim, #666666);
          }

          .terminal-input.has-error {
            border-color: var(--color-loss, #ff3333);
          }

          .terminal-input-hint {
            font-family: var(--font-mono, 'Fira Code', monospace);
            font-size: 0.75rem;
            color: var(--text-dim, #666666);
          }

          .terminal-input-error {
            font-family: var(--font-mono, 'Fira Code', monospace);
            font-size: 0.75rem;
            color: var(--color-loss, #ff3333);
          }
        `}</style>
      </div>
    );
  }
);

interface TerminalTextareaProps extends React.TextareaHTMLAttributes<HTMLTextAreaElement> {
  label?: string;
  error?: string;
  hint?: string;
}

/**
 * TerminalTextarea - Terminal-styled textarea
 */
export const TerminalTextarea = forwardRef<HTMLTextAreaElement, TerminalTextareaProps>(
  function TerminalTextarea({ label, error, hint, className = '', ...props }, ref) {
    const id = props.id || props.name || `textarea-${Math.random().toString(36).substr(2, 9)}`;

    return (
      <div className={`terminal-textarea-wrapper ${className}`}>
        {label && (
          <label htmlFor={id} className="terminal-textarea-label">
            {label}
          </label>
        )}
        <textarea
          ref={ref}
          id={id}
          className={`terminal-textarea ${error ? 'has-error' : ''}`}
          {...props}
        />
        {hint && !error && <span className="terminal-textarea-hint">{hint}</span>}
        {error && <span className="terminal-textarea-error">{error}</span>}
        <style jsx>{`
          .terminal-textarea-wrapper {
            display: flex;
            flex-direction: column;
            gap: 0.25rem;
          }

          .terminal-textarea-label {
            font-family: var(--font-mono, 'Fira Code', monospace);
            font-size: 0.75rem;
            font-weight: 600;
            color: var(--terminal-amber, #ffb000);
            text-transform: uppercase;
            letter-spacing: 0.05em;
          }

          .terminal-textarea {
            background-color: var(--bg-secondary, #111111);
            border: 1px solid var(--border-color, #333333);
            color: var(--text-primary, #e0e0e0);
            font-family: var(--font-mono, 'Fira Code', monospace);
            font-size: 0.875rem;
            padding: 0.5rem 0.75rem;
            outline: none;
            transition: border-color 0.15s ease;
            resize: vertical;
            min-height: 100px;
          }

          .terminal-textarea:focus {
            border-color: var(--terminal-green, #00ff41);
          }

          .terminal-textarea::placeholder {
            color: var(--text-dim, #666666);
          }

          .terminal-textarea.has-error {
            border-color: var(--color-loss, #ff3333);
          }

          .terminal-textarea-hint {
            font-family: var(--font-mono, 'Fira Code', monospace);
            font-size: 0.75rem;
            color: var(--text-dim, #666666);
          }

          .terminal-textarea-error {
            font-family: var(--font-mono, 'Fira Code', monospace);
            font-size: 0.75rem;
            color: var(--color-loss, #ff3333);
          }
        `}</style>
      </div>
    );
  }
);

interface TerminalSelectProps extends React.SelectHTMLAttributes<HTMLSelectElement> {
  label?: string;
  options: { value: string; label: string }[];
  error?: string;
}

/**
 * TerminalSelect - Terminal-styled select dropdown
 */
export const TerminalSelect = forwardRef<HTMLSelectElement, TerminalSelectProps>(
  function TerminalSelect({ label, options, error, className = '', ...props }, ref) {
    const id = props.id || props.name || `select-${Math.random().toString(36).substr(2, 9)}`;

    return (
      <div className={`terminal-select-wrapper ${className}`}>
        {label && (
          <label htmlFor={id} className="terminal-select-label">
            {label}
          </label>
        )}
        <select
          ref={ref}
          id={id}
          className={`terminal-select ${error ? 'has-error' : ''}`}
          {...props}
        >
          {options.map((opt) => (
            <option key={opt.value} value={opt.value}>
              {opt.label}
            </option>
          ))}
        </select>
        {error && <span className="terminal-select-error">{error}</span>}
        <style jsx>{`
          .terminal-select-wrapper {
            display: flex;
            flex-direction: column;
            gap: 0.25rem;
          }

          .terminal-select-label {
            font-family: var(--font-mono, 'Fira Code', monospace);
            font-size: 0.75rem;
            font-weight: 600;
            color: var(--terminal-amber, #ffb000);
            text-transform: uppercase;
            letter-spacing: 0.05em;
          }

          .terminal-select {
            background-color: var(--bg-secondary, #111111);
            border: 1px solid var(--border-color, #333333);
            color: var(--text-primary, #e0e0e0);
            font-family: var(--font-mono, 'Fira Code', monospace);
            font-size: 0.875rem;
            padding: 0.5rem 0.75rem;
            outline: none;
            transition: border-color 0.15s ease;
            cursor: pointer;
          }

          .terminal-select:focus {
            border-color: var(--terminal-green, #00ff41);
          }

          .terminal-select.has-error {
            border-color: var(--color-loss, #ff3333);
          }

          .terminal-select-error {
            font-family: var(--font-mono, 'Fira Code', monospace);
            font-size: 0.75rem;
            color: var(--color-loss, #ff3333);
          }
        `}</style>
      </div>
    );
  }
);

export default TerminalInput;
