'use client';

import React, { useState, useRef, useEffect } from 'react';

interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  timestamp: Date;
}

// Mock messages for UI development
const MOCK_MESSAGES: ChatMessage[] = [
  {
    id: '1',
    role: 'assistant',
    content: 'Woden online. Monitoring markets.',
    timestamp: new Date(Date.now() - 3600000),
  },
  {
    id: '2',
    role: 'user',
    content: 'What is the current status of AAPL?',
    timestamp: new Date(Date.now() - 3000000),
  },
  {
    id: '3',
    role: 'assistant',
    content: 'AAPL @ $178.42 (+1.2%). RSI: 58. Volume normal. No significant news. Setup looks bullish for swing entry.',
    timestamp: new Date(Date.now() - 2900000),
  },
];

interface ChatWindowProps {
  className?: string;
}

export function ChatWindow({ className = '' }: ChatWindowProps) {
  const [messages, setMessages] = useState<ChatMessage[]>(MOCK_MESSAGES);
  const [inputValue, setInputValue] = useState('');
  const [isTyping, setIsTyping] = useState(false);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  // Auto-scroll to bottom on new messages
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!inputValue.trim()) return;

    // Add user message
    const userMessage: ChatMessage = {
      id: Date.now().toString(),
      role: 'user',
      content: inputValue.trim(),
      timestamp: new Date(),
    };
    setMessages((prev) => [...prev, userMessage]);
    setInputValue('');

    // Simulate typing indicator and response
    setIsTyping(true);
    setTimeout(() => {
      const assistantMessage: ChatMessage = {
        id: (Date.now() + 1).toString(),
        role: 'assistant',
        content: 'Processing your request...',
        timestamp: new Date(),
      };
      setMessages((prev) => [...prev, assistantMessage]);
      setIsTyping(false);
    }, 1000);
  };

  const formatTime = (date: Date) => {
    return date.toLocaleTimeString('en-US', {
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
    });
  };

  return (
    <div className={`flex flex-col h-full ${className}`}>
      {/* Chat header */}
      <div className="px-2 py-1 border-b border-terminal-border flex-shrink-0">
        <span className="text-terminal-amber text-xs font-mono">
          ╔═ WODEN CHAT ═
        </span>
      </div>

      {/* Messages area */}
      <div className="flex-1 overflow-y-auto p-2 space-y-2 min-h-0">
        {messages.map((msg) => (
          <div
            key={msg.id}
            className={`text-xs font-mono ${
              msg.role === 'user' ? 'text-terminal-cyan' : 'text-terminal-text'
            }`}
          >
            <div className="flex items-start gap-1">
              <span className="text-terminal-text-muted flex-shrink-0">
                [{formatTime(msg.timestamp)}]
              </span>
              <span
                className={`flex-shrink-0 ${
                  msg.role === 'user' ? 'text-terminal-cyan' : 'text-terminal-green'
                }`}
              >
                {msg.role === 'user' ? '>' : 'W:'}
              </span>
              <span className="break-words">{msg.content}</span>
            </div>
          </div>
        ))}

        {/* Typing indicator */}
        {isTyping && (
          <div className="text-xs font-mono text-terminal-text-muted">
            <span className="text-terminal-green">W:</span>
            <span className="animate-pulse"> ...</span>
          </div>
        )}

        <div ref={messagesEndRef} />
      </div>

      {/* Input area */}
      <form onSubmit={handleSubmit} className="flex-shrink-0 border-t border-terminal-border p-2">
        <div className="flex items-center gap-1">
          <span className="text-terminal-green text-xs font-mono">&gt;</span>
          <input
            ref={inputRef}
            type="text"
            value={inputValue}
            onChange={(e) => setInputValue(e.target.value)}
            placeholder="Ask Woden..."
            className="
              flex-1
              bg-transparent
              text-terminal-text
              text-xs
              font-mono
              outline-none
              placeholder:text-terminal-text-muted
            "
            aria-label="Chat input"
          />
        </div>
      </form>
    </div>
  );
}

export default ChatWindow;
