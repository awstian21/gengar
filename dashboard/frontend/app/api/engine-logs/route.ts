import { NextResponse } from 'next/server';
import fs from 'fs';
import path from 'path';
import readline from 'readline';

// If bot tunnel is configured, proxy to it
async function fetchFromBot(url: string): Promise<Response | null> {
  const botUrl = process.env.GENGAR_BOT_URL;
  if (!botUrl) return null;
  try {
    return await fetch(`${botUrl}${url}`, {
      signal: AbortSignal.timeout(5000),
      headers: { 'User-Agent': 'vercel-proxy/1.0' },
    });
  } catch {
    return null;
  }
}

// Local dev path first; fall back to a bundled snapshot for Vercel.
const LOG_PATH_LOCAL = path.join('D:', 'claude', 'polybot', 'logs', 'engine.log');
const LOG_PATH_BUNDLED = path.join(process.cwd(), 'public', 'data', 'engine.log');

// Lines to ALWAYS skip (too noisy, no trading decision content)
const SKIP_PATTERNS = [
  /\[BLOCK\]/,
  /ARB_SCAN\] REST scan:/,        // "REST scan: 9 pares en 0.7s" — no decision
  /sigma_\w+=0\.00000/,           // flat sigma updates
  /LAT_ARB\] sigma_/,             // sigma calibration spam
];

// Lines to ALWAYS include (meaningful decisions/events)
const INCLUDE_PATTERNS = [
  /\[AUTO_BTC\]/,
  /\[AUTO_SOL\]/,                  // v9.1+
  /\[AUTO_XRP\]/,                  // v9.1+
  /\[WEEKLY_CRYPTO\]/,
  /\[GENGAR\]/,
  /\[GENGAR_ELITE\]/,
  /\[GENGAR_BTC\]/,
  /\[ELITE_COPY\]/,
  /\[COPY\]/,
  /\[HAUNTER\]/,
  /\[KELLY\]/,
  /\[CAPITAL\]/,
  /\[TRADE\]/,
  /\[ARB_SCAN\](?!.*REST scan)/,
  /\[LAT_ARB\](?!.*sigma_)/,
  /ORDER FILLED/,
  /WIN|LOSS|SKIP|REJECT|FILL|ENTRY|EXIT|ORDER|BUY|SELL/,
  /TRADE_OPEN|TRADE_CLOSE/,
  /edge=|gap=|Evaluando|indicators/,
  /BTC state:|DIVERGEN|ALINEADO|streak/,  // v9.3 BTC correlation filters
  /skip:/i,
  /Razones skip/i,
];

export interface EngineLogLine {
  ts: string;       // ISO timestamp
  level: string;    // INFO / WARNING / ERROR
  tag: string;      // [AUTO_BTC], [COPY], etc.
  message: string;  // rest of message
  raw: string;
}

function parseLine(raw: string): EngineLogLine | null {
  // Format: "2026-04-08 16:17:15,772 INFO     [TAG] message"
  const m = raw.match(/^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}),\d+ (\w+)\s+(\[\w+\])\s*(.*)$/);
  if (!m) return null;
  const [, dateStr, level, tag, message] = m;
  return {
    ts: new Date(dateStr.replace(' ', 'T') + 'Z').toISOString(),
    level,
    tag,
    message: message.trim(),
    raw,
  };
}

export async function GET(req: Request) {
  const { searchParams } = new URL(req.url);
  const n = Math.min(200, parseInt(searchParams.get('n') ?? '50'));
  const since = searchParams.get('since'); // ISO timestamp — return only newer

  // Try bot tunnel proxy first
  const botRes = await fetchFromBot(`/api/logs?n=${n}${since ? `&since=${encodeURIComponent(since)}` : ''}`);
  if (botRes?.ok) {
    const data = await botRes.json();
    return NextResponse.json(data);
  }

  try {
    const logPath = fs.existsSync(LOG_PATH_LOCAL) ? LOG_PATH_LOCAL : LOG_PATH_BUNDLED;
    if (!fs.existsSync(logPath)) {
      return NextResponse.json({ lines: [], error: 'log not found' });
    }

    const lines: EngineLogLine[] = [];
    const rl = readline.createInterface({
      input: fs.createReadStream(logPath, { encoding: 'utf8' }),
      crlfDelay: Infinity,
    });

    for await (const raw of rl) {
      // Skip noisy patterns first
      if (SKIP_PATTERNS.some(p => p.test(raw))) continue;

      const parsed = parseLine(raw);
      if (!parsed) continue;

      // Only include meaningful decision lines
      if (!INCLUDE_PATTERNS.some(p => p.test(raw))) continue;

      // Dedupe CAPITAL lines: only show if P&L changed from previous
      if (raw.includes('[CAPITAL]')) {
        const lastCapital = lines.filter(l => l.tag === '[CAPITAL]').at(-1);
        if (lastCapital && lastCapital.message === parsed.message) continue;
      }

      // Filter by since timestamp
      if (since && parsed.ts <= since) continue;
      lines.push(parsed);
    }

    // Return last n lines
    return NextResponse.json({ lines: lines.slice(-n) });
  } catch (e) {
    return NextResponse.json({ lines: [], error: String(e) });
  }
}
