'use client';

import React, { useState } from 'react';
import { TerminalPanel } from '@/components/shared/TerminalPanel';
import { TerminalText } from '@/components/shared/TerminalText';

interface NewsItem {
  id: string;
  source: string;
  headline: string;
  symbol?: string;
  sentiment: 'bullish' | 'bearish' | 'neutral';
  timestamp: string;
}

interface WatchlistItem {
  symbol: string;
  name: string;
  price: number;
  change: number;
  changePercent: number;
  volume: string;
}

type SourceTab = 'news' | 'watchlist' | 'signals';

/**
 * SourcesPanel - MVP mockup showing news items, watchlist, and signals
 * Uses static data for initial implementation
 */
export function SourcesPanel() {
  const [activeTab, setActiveTab] = useState<SourceTab>('news');

  // Mock news data
  const newsItems: NewsItem[] = [
    {
      id: '1',
      source: 'MarketWatch',
      headline: 'Fed signals potential rate pause in upcoming meeting',
      sentiment: 'bullish',
      timestamp: new Date().toISOString(),
    },
    {
      id: '2',
      source: 'Reuters',
      headline: 'Tech sector leads morning gains on strong earnings',
      symbol: 'QQQ',
      sentiment: 'bullish',
      timestamp: new Date(Date.now() - 1800000).toISOString(),
    },
    {
      id: '3',
      source: 'Bloomberg',
      headline: 'Oil prices drop on demand concerns',
      symbol: 'USO',
      sentiment: 'bearish',
      timestamp: new Date(Date.now() - 3600000).toISOString(),
    },
    {
      id: '4',
      source: 'CNBC',
      headline: 'Apple announces new product lineup for fall',
      symbol: 'AAPL',
      sentiment: 'neutral',
      timestamp: new Date(Date.now() - 7200000).toISOString(),
    },
    {
      id: '5',
      source: 'WSJ',
      headline: 'Regional banks show signs of stabilization',
      sentiment: 'bullish',
      timestamp: new Date(Date.now() - 10800000).toISOString(),
    },
  ];

  // Mock watchlist data
  const watchlistItems: WatchlistItem[] = [
    { symbol: 'AAPL', name: 'Apple Inc', price: 178.42, change: 2.15, changePercent: 1.22, volume: '45.2M' },
    { symbol: 'MSFT', name: 'Microsoft', price: 378.91, change: -1.23, changePercent: -0.32, volume: '22.1M' },
    { symbol: 'GOOGL', name: 'Alphabet', price: 141.80, change: 0.85, changePercent: 0.60, volume: '18.5M' },
    { symbol: 'AMZN', name: 'Amazon', price: 178.25, change: 3.42, changePercent: 1.96, volume: '35.8M' },
    { symbol: 'NVDA', name: 'NVIDIA', price: 875.28, change: 12.45, changePercent: 1.44, volume: '42.3M' },
    { symbol: 'META', name: 'Meta', price: 505.75, change: -2.80, changePercent: -0.55, volume: '15.2M' },
  ];

  // Mock signals data
  const signals = [
    { id: '1', type: 'pattern', symbol: 'AAPL', signal: 'Bullish flag breakout', confidence: 0.82 },
    { id: '2', type: 'volume', symbol: 'NVDA', signal: 'Unusual volume spike', confidence: 0.75 },
    { id: '3', type: 'momentum', symbol: 'AMZN', signal: 'RSI oversold bounce', confidence: 0.68 },
  ];

  const getSentimentColor = (sentiment: NewsItem['sentiment']): 'profit' | 'loss' | 'dim' => {
    switch (sentiment) {
      case 'bullish':
        return 'profit';
      case 'bearish':
        return 'loss';
      default:
        return 'dim';
    }
  };

  const getSentimentSymbol = (sentiment: NewsItem['sentiment']): string => {
    switch (sentiment) {
      case 'bullish':
        return '+';
      case 'bearish':
        return '-';
      default:
        return '~';
    }
  };

  const formatTime = (timestamp: string): string => {
    const date = new Date(timestamp);
    const now = new Date();
    const diffMs = now.getTime() - date.getTime();
    const diffMins = Math.floor(diffMs / 60000);

    if (diffMins < 1) return 'now';
    if (diffMins < 60) return `${diffMins}m ago`;
    const diffHours = Math.floor(diffMins / 60);
    if (diffHours < 24) return `${diffHours}h ago`;
    return date.toLocaleDateString();
  };

  return (
    <div className="sources-panel">
      <TerminalPanel title="SOURCES">
        {/* Tab Navigation */}
        <div className="tab-nav">
          <button
            className={`tab-btn ${activeTab === 'news' ? 'active' : ''}`}
            onClick={() => setActiveTab('news')}
          >
            NEWS
          </button>
          <button
            className={`tab-btn ${activeTab === 'watchlist' ? 'active' : ''}`}
            onClick={() => setActiveTab('watchlist')}
          >
            WATCHLIST
          </button>
          <button
            className={`tab-btn ${activeTab === 'signals' ? 'active' : ''}`}
            onClick={() => setActiveTab('signals')}
          >
            SIGNALS
          </button>
        </div>

        {/* Tab Content */}
        <div className="tab-content">
          {/* News Tab */}
          {activeTab === 'news' && (
            <div className="news-list">
              {newsItems.map((item) => (
                <div key={item.id} className="news-item">
                  <div className="news-header">
                    <TerminalText variant={getSentimentColor(item.sentiment)} className="sentiment-indicator">
                      [{getSentimentSymbol(item.sentiment)}]
                    </TerminalText>
                    <TerminalText dim className="news-source">{item.source}</TerminalText>
                    {item.symbol && (
                      <TerminalText variant="amber" className="news-symbol">${item.symbol}</TerminalText>
                    )}
                    <TerminalText dim className="news-time">{formatTime(item.timestamp)}</TerminalText>
                  </div>
                  <div className="news-headline">
                    <TerminalText>{item.headline}</TerminalText>
                  </div>
                </div>
              ))}
            </div>
          )}

          {/* Watchlist Tab */}
          {activeTab === 'watchlist' && (
            <div className="watchlist">
              <div className="watchlist-header">
                <TerminalText dim className="col-symbol">SYMBOL</TerminalText>
                <TerminalText dim className="col-price">PRICE</TerminalText>
                <TerminalText dim className="col-change">CHG%</TerminalText>
                <TerminalText dim className="col-volume">VOL</TerminalText>
              </div>
              {watchlistItems.map((item) => (
                <div key={item.symbol} className="watchlist-row">
                  <div className="col-symbol">
                    <TerminalText variant="amber">{item.symbol}</TerminalText>
                  </div>
                  <div className="col-price">
                    <TerminalText>${item.price.toFixed(2)}</TerminalText>
                  </div>
                  <div className="col-change">
                    <TerminalText variant={item.change >= 0 ? 'profit' : 'loss'}>
                      {item.change >= 0 ? '+' : ''}{item.changePercent.toFixed(2)}%
                    </TerminalText>
                  </div>
                  <div className="col-volume">
                    <TerminalText dim>{item.volume}</TerminalText>
                  </div>
                </div>
              ))}
            </div>
          )}

          {/* Signals Tab */}
          {activeTab === 'signals' && (
            <div className="signals-list">
              {signals.map((signal) => (
                <div key={signal.id} className="signal-item">
                  <div className="signal-header">
                    <TerminalText variant="amber">${signal.symbol}</TerminalText>
                    <TerminalText dim className="signal-type">[{signal.type.toUpperCase()}]</TerminalText>
                  </div>
                  <div className="signal-content">
                    <TerminalText>{signal.signal}</TerminalText>
                  </div>
                  <div className="signal-confidence">
                    <TerminalText dim>Confidence:</TerminalText>
                    <TerminalText variant="green">{(signal.confidence * 100).toFixed(0)}%</TerminalText>
                  </div>
                </div>
              ))}
              {signals.length === 0 && (
                <TerminalText dim>No active signals</TerminalText>
              )}
            </div>
          )}
        </div>
      </TerminalPanel>

      <style jsx>{`
        .sources-panel {
          display: flex;
          flex-direction: column;
          height: 100%;
        }

        .tab-nav {
          display: flex;
          gap: 0.25rem;
          margin-bottom: 0.75rem;
          border-bottom: 1px solid var(--border-color, #333333);
          padding-bottom: 0.5rem;
        }

        .tab-btn {
          background: none;
          border: none;
          font-family: var(--font-mono, 'Fira Code', monospace);
          font-size: 0.75rem;
          color: var(--text-dim, #666666);
          padding: 0.25rem 0.5rem;
          cursor: pointer;
          transition: color 0.15s ease;
        }

        .tab-btn:hover {
          color: var(--terminal-green, #00ff41);
        }

        .tab-btn.active {
          color: var(--terminal-amber, #ffb000);
          border-bottom: 1px solid var(--terminal-amber, #ffb000);
          margin-bottom: -0.5625rem;
        }

        .tab-content {
          flex: 1;
          overflow-y: auto;
        }

        /* News Styles */
        .news-list {
          display: flex;
          flex-direction: column;
          gap: 0.75rem;
        }

        .news-item {
          padding-bottom: 0.5rem;
          border-bottom: 1px solid var(--border-color, #333333);
        }

        .news-item:last-child {
          border-bottom: none;
        }

        .news-header {
          display: flex;
          align-items: center;
          gap: 0.5rem;
          margin-bottom: 0.25rem;
          font-size: 0.75rem;
        }

        :global(.news-header .sentiment-indicator) {
          flex-shrink: 0;
        }

        :global(.news-header .news-source) {
          flex-shrink: 0;
        }

        :global(.news-header .news-symbol) {
          flex-shrink: 0;
        }

        :global(.news-header .news-time) {
          margin-left: auto;
          flex-shrink: 0;
        }

        .news-headline {
          font-size: 0.8125rem;
          line-height: 1.4;
        }

        /* Watchlist Styles */
        .watchlist {
          display: flex;
          flex-direction: column;
          font-size: 0.8125rem;
        }

        .watchlist-header {
          display: flex;
          padding-bottom: 0.375rem;
          margin-bottom: 0.375rem;
          border-bottom: 1px solid var(--border-color, #333333);
        }

        .watchlist-row {
          display: flex;
          padding: 0.25rem 0;
          border-bottom: 1px solid rgba(51, 51, 51, 0.5);
        }

        .watchlist-row:last-child {
          border-bottom: none;
        }

        .col-symbol {
          flex: 1;
          min-width: 60px;
        }

        .col-price {
          flex: 1;
          text-align: right;
          min-width: 70px;
        }

        .col-change {
          flex: 1;
          text-align: right;
          min-width: 60px;
        }

        .col-volume {
          flex: 1;
          text-align: right;
          min-width: 50px;
        }

        /* Signals Styles */
        .signals-list {
          display: flex;
          flex-direction: column;
          gap: 0.75rem;
        }

        .signal-item {
          padding: 0.5rem;
          background-color: rgba(0, 0, 0, 0.2);
          border-left: 2px solid var(--terminal-green, #00ff41);
        }

        .signal-header {
          display: flex;
          align-items: center;
          gap: 0.5rem;
          margin-bottom: 0.25rem;
        }

        :global(.signal-header .signal-type) {
          font-size: 0.75rem;
        }

        .signal-content {
          font-size: 0.8125rem;
          margin-bottom: 0.25rem;
        }

        .signal-confidence {
          display: flex;
          gap: 0.5rem;
          font-size: 0.75rem;
        }
      `}</style>
    </div>
  );
}

export default SourcesPanel;
