import type { Metadata } from 'next';
import { JetBrains_Mono } from 'next/font/google';
import './globals.css';
import { GENGARGamificationProvider } from '@/components/ShareEngine';
import { SoundEngineProvider } from '@/components/SoundEngineProvider';

const jetbrainsMono = JetBrains_Mono({
  subsets: ['latin'],
  weight: ['300', '400', '500', '600', '700', '800'],
  variable: '--font-jetbrains',
  display: 'swap',
});

export const metadata: Metadata = {
  title: 'GENGAR OS — Quant Terminal',
  description: 'Polymarket trading engine — overpowered quantitative terminal',
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`dark ${jetbrainsMono.variable}`}>
      <body
        className="bg-black text-matrix h-screen overflow-hidden"
        style={{ fontFamily: 'var(--font-jetbrains), "JetBrains Mono", "Fira Code", monospace' }}
      >
        {/*
          GENGARGamificationProvider already wraps SoundEngineProvider internally.
          We do NOT double-wrap SoundEngineProvider here to avoid duplicate context.
          Layout: GENGARGamificationProvider → SoundEngineProvider (inside) → GamificationProvider → children
        */}
        <GENGARGamificationProvider>
          {children}
        </GENGARGamificationProvider>
      </body>
    </html>
  );
}
