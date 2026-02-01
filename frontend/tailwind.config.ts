import type { Config } from 'tailwindcss';

const config: Config = {
  content: [
    './src/pages/**/*.{js,ts,jsx,tsx,mdx}',
    './src/components/**/*.{js,ts,jsx,tsx,mdx}',
    './src/app/**/*.{js,ts,jsx,tsx,mdx}',
  ],
  theme: {
    extend: {
      colors: {
        'terminal': {
          'bg': '#0a0a0a',
          'bg-secondary': '#111111',
          'green': '#00ff41',
          'green-dim': '#00cc33',
          'amber': '#ffb000',
          'profit': '#00ff41',
          'loss': '#ff3333',
          'warning': '#ffcc00',
          'text': '#e0e0e0',
          'text-dim': '#888888',
          'border': '#333333',
        },
      },
      fontFamily: {
        'mono': ['Fira Code', 'JetBrains Mono', 'Consolas', 'Monaco', 'monospace'],
      },
      animation: {
        'blink': 'blink 1s step-end infinite',
        'pulse-green': 'pulse-green 2s infinite',
        'scanline': 'scanline 8s linear infinite',
      },
      keyframes: {
        blink: {
          '0%, 100%': { opacity: '1' },
          '50%': { opacity: '0' },
        },
        'pulse-green': {
          '0%, 100%': { boxShadow: '0 0 5px #00ff41' },
          '50%': { boxShadow: '0 0 20px #00ff41' },
        },
        scanline: {
          '0%': { transform: 'translateY(-100%)' },
          '100%': { transform: 'translateY(100%)' },
        },
      },
    },
  },
  plugins: [],
};

export default config;
