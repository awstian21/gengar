import type { Config } from 'tailwindcss';

const config: Config = {
  content: [
    './app/**/*.{ts,tsx}',
    './components/**/*.{ts,tsx}',
    './src/**/*.{ts,tsx}',
    './lib/**/*.{ts,tsx}',
    './hooks/**/*.{ts,tsx}',
  ],
  theme: {
    extend: {
      colors: {
        matrix: '#00FF41',
        'matrix-dim': '#00FF4166',
        'matrix-dark': '#003300',
        'matrix-mid': '#00CC33',
        'matrix-hi': '#00FF88',
        'matrix-soft': '#88FF88',
        red: {
          accent: '#C0184A',   // wine/burgundy — menos chillón
          dim: '#C0184A66',
        },
        // Keep cyan/gold aliases pointing to matrix greens so old classes still compile
        cyan: {
          accent: '#00CC33',
          dim: '#00CC3366',
        },
        gold: {
          accent: '#00FF88',
          dim: '#00FF8866',
        },
        terminal: {
          bg: '#000000',
          surface: '#050505',
          border: '#00FF4111',
          'border-active': '#00FF4155',
          text: '#00FF41',
          'text-dim': '#00FF4199',
          // Brightened from #1a3a1a so labels (v2.1 // POLYMARKET, UTC, LOCAL,
          // StatPill labels) are clearly readable on black backgrounds.
          muted: '#5FD279',
          'muted-low': '#3C8A4C',
          dark: '#0a0a0a',
        },
        // Legacy - keep for existing components
        gengar: {
          purple: '#7852FF',
          green: '#00FF41',
          red: '#FF0040',
          amber: '#00FF88',
          bg: '#000000',
          surface: '#050505',
          border: '#00FF4111',
        },
      },
      fontFamily: {
        mono: ['JetBrains Mono', 'Fira Code', 'Courier New', 'monospace'],
      },
      fontSize: {
        '2xs': ['0.625rem', { lineHeight: '0.875rem' }],
        '3xs': ['0.5rem', { lineHeight: '0.75rem' }],
      },
      animation: {
        'pulse-slow': 'pulse 3s cubic-bezier(0.4, 0, 0.6, 1) infinite',
        'scan': 'scan 8s linear infinite',
        'flicker': 'flicker 8s infinite',
      },
      keyframes: {
        scan: {
          '0%': { transform: 'translateY(-100%)' },
          '100%': { transform: 'translateY(100%)' },
        },
      },
      boxShadow: {
        'glow-green': '0 0 8px #00FF4133, 0 0 16px #00FF4111',
        'glow-green-lg': '0 0 16px #00FF4155, 0 0 32px #00FF4122',
        'glow-red': '0 0 8px #FF004033, 0 0 16px #FF004011',
        'glow-cyan': '0 0 8px #00CC3333, 0 0 16px #00CC3311',
        'glow-gold': '0 0 8px #00FF8833, 0 0 16px #00FF8811',
      },
    },
  },
  plugins: [],
};

export default config;
