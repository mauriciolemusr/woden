'use client';

import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import type { ReactNode } from 'react';

function formatDollar(value: number): string {
  return new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: 'USD',
    minimumFractionDigits: 2,
  }).format(value);
}

function formatFinancialContent(content: string): string {
  let formatted = content.replace(
    /\$([0-9]+(?:,[0-9]{3})*(?:\.[0-9]{1,2})?)/g,
    (match, num) => {
      const value = parseFloat(num.replace(/,/g, ''));
      if (isNaN(value)) return match;
      return formatDollar(value);
    },
  );

  formatted = formatted.replace(
    /([+-])(\d+(?:\.\d+)?)%/g,
    (_match, sign, num) => {
      const color = sign === '+' ? 'text-woden-profit' : 'text-woden-loss';
      return `<span class="${color} font-medium font-tabular">${sign}${num}%</span>`;
    },
  );

  return formatted;
}

const assistantComponents = {
  p: ({ children }: { children?: ReactNode }) => {
    if (typeof children === 'string') {
      const formatted = formatFinancialContent(children);
      if (formatted !== children) {
        return (
          <p
            className="mb-2 last:mb-0"
            dangerouslySetInnerHTML={{ __html: formatted }}
          />
        );
      }
    }
    return <p className="mb-2 last:mb-0">{children}</p>;
  },
  code: ({ className, children }: { className?: string; children?: ReactNode }) => {
    const isInline = !className;
    if (isInline) {
      return (
        <code className="bg-woden-bg/50 px-1.5 py-0.5 rounded text-sm text-woden-accent">
          {children}
        </code>
      );
    }
    return (
      <code className={`block bg-woden-bg/50 p-3 rounded text-sm overflow-x-auto ${className || ''}`}>
        {children}
      </code>
    );
  },
  pre: ({ children }: { children?: ReactNode }) => (
    <pre className="bg-woden-bg/50 rounded-lg overflow-hidden my-2">{children}</pre>
  ),
  table: ({ children }: { children?: ReactNode }) => (
    <div className="overflow-x-auto my-2">
      <table className="w-full text-sm border-collapse">{children}</table>
    </div>
  ),
  th: ({ children }: { children?: ReactNode }) => (
    <th className="text-left text-woden-muted text-xs font-medium px-2 py-1.5 border-b border-woden-border">
      {children}
    </th>
  ),
  td: ({ children }: { children?: ReactNode }) => (
    <td className="px-2 py-1.5 border-b border-woden-border/50 font-tabular">{children}</td>
  ),
  a: ({ children, href }: { children?: ReactNode; href?: string }) => (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      className="text-woden-accent underline underline-offset-2 hover:text-woden-accent-dim"
    >
      {children}
    </a>
  ),
  ul: ({ children }: { children?: ReactNode }) => (
    <ul className="list-disc list-inside mb-2 space-y-0.5">{children}</ul>
  ),
  ol: ({ children }: { children?: ReactNode }) => (
    <ol className="list-decimal list-inside mb-2 space-y-0.5">{children}</ol>
  ),
  strong: ({ children }: { children?: ReactNode }) => (
    <strong className="font-semibold text-woden-text">{children}</strong>
  ),
};

const systemComponents = {
  p: ({ children }: { children?: ReactNode }) => <p className="mb-1.5 last:mb-0">{children}</p>,
  strong: ({ children }: { children?: ReactNode }) => (
    <strong className="font-semibold text-woden-text">{children}</strong>
  ),
  code: ({ children }: { children?: ReactNode }) => (
    <code className="bg-woden-bg/50 px-1 py-0.5 rounded text-woden-accent">{children}</code>
  ),
  table: ({ children }: { children?: ReactNode }) => (
    <div className="overflow-x-auto my-1.5">
      <table className="w-full text-xs border-collapse">{children}</table>
    </div>
  ),
  th: ({ children }: { children?: ReactNode }) => (
    <th className="text-left text-woden-muted font-medium px-2 py-1 border-b border-woden-border">
      {children}
    </th>
  ),
  td: ({ children }: { children?: ReactNode }) => (
    <td className="px-2 py-1 border-b border-woden-border/50 font-tabular">{children}</td>
  ),
};

interface MarkdownContentProps {
  content: string;
  variant?: 'assistant' | 'system';
}

export function MarkdownContent({ content, variant = 'assistant' }: MarkdownContentProps) {
  const components = variant === 'system' ? systemComponents : assistantComponents;
  return (
    <ReactMarkdown remarkPlugins={[remarkGfm]} components={components as any}>
      {content}
    </ReactMarkdown>
  );
}

export default MarkdownContent;
