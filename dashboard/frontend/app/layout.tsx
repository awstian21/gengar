import type { Metadata } from 'next';
import './globals.css';
import { GENGARGamificationProvider } from '@/components/ShareEngine';

export const metadata: Metadata = {
  title: 'GENGAR OS — Trading Dashboard',
  description: 'Polymarket trading engine visualizer',
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className="dark">
      <body className="bg-[#0D0D12] text-[#E2E8F0] h-screen overflow-hidden">
        <GENGARGamificationProvider>
          {children}
        </GENGARGamificationProvider>
      </body>
    </html>
  );
}
