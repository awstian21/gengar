import type { Config } from 'tailwindcss';
const config: Config = {
  content: ['./app/**/*.{ts,tsx}', './components/**/*.{ts,tsx}', './lib/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        gengar: { purple: '#7852FF', green: '#00FF41', red: '#FF2A55', amber: '#FFB800', bg: '#0D0D12', surface: '#13131A', border: '#1E1E2E' }
      },
      fontFamily: { mono: ['JetBrains Mono', 'monospace'] }
    }
  },
  plugins: []
};
export default config;
