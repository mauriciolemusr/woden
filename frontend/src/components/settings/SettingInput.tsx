'use client';

import { useState, useRef, useEffect, useCallback } from 'react';

interface SettingInputProps {
  value: string;
  onSave: (value: string) => void;
  type?: 'text' | 'number';
  disabled?: boolean;
}

export function SettingInput({ value, onSave, type = 'text', disabled }: SettingInputProps) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(value);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (editing) inputRef.current?.focus();
  }, [editing]);

  useEffect(() => {
    setDraft(value);
  }, [value]);

  const handleSave = useCallback(() => {
    setEditing(false);
    if (draft !== value) onSave(draft);
  }, [draft, value, onSave]);

  const handleKeyDown = useCallback(
    (e: React.KeyboardEvent) => {
      if (e.key === 'Enter') handleSave();
      if (e.key === 'Escape') {
        setDraft(value);
        setEditing(false);
      }
    },
    [handleSave, value],
  );

  if (disabled) {
    return <span className="text-sm text-woden-muted">{value}</span>;
  }

  if (!editing) {
    return (
      <button
        onClick={() => setEditing(true)}
        className="rounded px-2 py-0.5 text-right text-sm text-woden-text transition-colors hover:bg-woden-border/40"
      >
        {value || <span className="italic text-woden-muted">empty</span>}
      </button>
    );
  }

  return (
    <input
      ref={inputRef}
      type={type}
      value={draft}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={handleSave}
      onKeyDown={handleKeyDown}
      className="w-32 rounded border border-woden-accent/40 bg-woden-bg px-2 py-0.5 text-right text-sm text-woden-text outline-none focus:border-woden-accent"
    />
  );
}

export default SettingInput;
