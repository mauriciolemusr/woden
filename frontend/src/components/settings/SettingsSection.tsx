'use client';

import { useState, type ReactNode } from 'react';

interface SettingsSectionProps {
  title: string;
  icon?: ReactNode;
  defaultOpen?: boolean;
  children: ReactNode;
}

function ChevronIcon({ open }: { open: boolean }) {
  return (
    <svg
      width="16"
      height="16"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={`transition-transform duration-200 ${open ? 'rotate-90' : ''}`}
    >
      <path d="m9 18 6-6-6-6" />
    </svg>
  );
}

export function SettingsSection({ title, icon, defaultOpen = false, children }: SettingsSectionProps) {
  const [open, setOpen] = useState(defaultOpen);

  return (
    <div className={`border-l-2 transition-colors ${open ? 'border-woden-accent' : 'border-transparent'}`}>
      <button
        onClick={() => setOpen(!open)}
        className="flex w-full items-center gap-2 px-3 py-2.5 text-left transition-colors hover:bg-woden-border/20"
      >
        <ChevronIcon open={open} />
        {icon && <span className="text-woden-accent">{icon}</span>}
        <span className="text-sm font-medium text-woden-text">{title}</span>
      </button>

      {open && (
        <div className="animate-woden-fadein pb-1">
          {children}
        </div>
      )}
    </div>
  );
}

export default SettingsSection;
