// app/api/xp/route.ts — XP state persistence via filesystem
// Reads/writes D:\claude\polybot\logs\xp_state.json

import { NextResponse } from 'next/server';
import { promises as fs } from 'fs';
import path from 'path';

// Local engine path (dev) or bundled snapshot (Vercel)
const XP_FILE_LOCAL = path.join('D:', 'claude', 'polybot', 'logs', 'xp_state.json');
const XP_FILE_BUNDLED = path.join(process.cwd(), 'public', 'data', 'xp_state.json');

function getXPFile(): string {
  try { if (require('fs').existsSync(XP_FILE_LOCAL)) return XP_FILE_LOCAL; } catch {}
  return XP_FILE_BUNDLED;
}
const XP_FILE = getXPFile();

interface XPPersistState {
  xp: number;
  level: number;
  wins: number;
  losses: number;
  streak: number;
  achievements: string[];
}

const DEFAULT_STATE: XPPersistState = {
  xp: 0,
  level: 0,
  wins: 0,
  losses: 0,
  streak: 0,
  achievements: [],
};

async function readState(): Promise<XPPersistState> {
  try {
    const raw = await fs.readFile(XP_FILE, 'utf-8');
    const parsed = JSON.parse(raw) as Partial<XPPersistState>;
    return {
      xp: typeof parsed.xp === 'number' ? parsed.xp : 0,
      level: typeof parsed.level === 'number' ? parsed.level : 0,
      wins: typeof parsed.wins === 'number' ? parsed.wins : 0,
      losses: typeof parsed.losses === 'number' ? parsed.losses : 0,
      streak: typeof parsed.streak === 'number' ? parsed.streak : 0,
      achievements: Array.isArray(parsed.achievements) ? parsed.achievements : [],
    };
  } catch {
    return { ...DEFAULT_STATE };
  }
}

async function writeState(state: XPPersistState): Promise<void> {
  await fs.writeFile(XP_FILE, JSON.stringify(state, null, 2), 'utf-8');
}

export async function GET(): Promise<NextResponse> {
  const state = await readState();
  return NextResponse.json(state);
}

export async function POST(request: Request): Promise<NextResponse> {
  try {
    const body = await request.json() as Partial<XPPersistState>;

    // Validate and sanitize
    const state: XPPersistState = {
      xp: typeof body.xp === 'number' && body.xp >= 0 ? body.xp : 0,
      level: typeof body.level === 'number' ? body.level : 0,
      wins: typeof body.wins === 'number' && body.wins >= 0 ? body.wins : 0,
      losses: typeof body.losses === 'number' && body.losses >= 0 ? body.losses : 0,
      streak: typeof body.streak === 'number' && body.streak >= 0 ? body.streak : 0,
      achievements: Array.isArray(body.achievements) ? body.achievements.filter(a => typeof a === 'string') : [],
    };

    await writeState(state);
    return NextResponse.json({ ok: true, state });
  } catch (err) {
    const message = err instanceof Error ? err.message : 'unknown error';
    return NextResponse.json({ ok: false, error: message }, { status: 500 });
  }
}
