import type { Config } from 'tailwindcss';

const config: Config = {
  content: [
    './src/components/**/*.{js,ts,jsx,tsx,mdx}',
    './src/app/**/*.{js,ts,jsx,tsx,mdx}',
  ],
  theme: {
    extend: {
      colors: {
        woden: {
          bg: '#1a1a2e',
          surface: '#16213e',
          text: '#e8e6e3',
          muted: '#8b8b8b',
          accent: '#d4a574',
          'accent-dim': '#b8895e',
          profit: '#4ade80',
          loss: '#f87171',
          border: '#2a2a4a',
        },
        mimir: '#7aa2d4',
      },
      fontFamily: {
        sans: ['var(--font-inter)', 'system-ui', 'sans-serif'],
      },
      fontWeight: {
        normal: '400',
        medium: '500',
        semibold: '600',
      },
      transitionDuration: {
        DEFAULT: '150ms',
      },
      transitionTimingFunction: {
        DEFAULT: 'ease',
      },
      keyframes: {
        'woden-pulse': {
          '0%, 100%': { opacity: '1' },
          '50%': { opacity: '0.5' },
        },
        'woden-fadein': {
          from: { opacity: '0', transform: 'translateY(4px)' },
          to: { opacity: '1', transform: 'translateY(0)' },
        },
        'woden-glow': {
          '0%, 100%': { boxShadow: '0 0 8px 2px rgba(212,165,116,0.15)' },
          '50%': { boxShadow: '0 0 16px 4px rgba(212,165,116,0.3)' },
        },
        'woden-slidein-right': {
          from: { transform: 'translateX(100%)' },
          to: { transform: 'translateX(0)' },
        },
      },
      animation: {
        'woden-pulse': 'woden-pulse 2s ease-in-out infinite',
        'woden-fadein': 'woden-fadein 200ms ease-out',
        'woden-glow': 'woden-glow 2.5s ease-in-out infinite',
        'woden-slidein-right': 'woden-slidein-right 250ms ease-out',
      },
    },
  },
  plugins: [],
};

export default config;
