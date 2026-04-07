#!/usr/bin/env node
/**
 * GENGAR OS — Sound Asset Generator
 * Genera los 8 archivos .mp3 del audio engine via ElevenLabs SFX API v2
 * Uso: node generate-sounds.mjs
 * Requiere: ELEVENLABS_API_KEY en entorno o hardcodeada abajo
 */

import { createWriteStream, mkdirSync, existsSync } from 'fs';
import { pipeline } from 'stream/promises';
import { Readable } from 'stream';
import path from 'path';
import { fileURLToPath } from 'url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

// ─── CONFIG ───────────────────────────────────────────────────────
const API_KEY    = process.env.ELEVENLABS_API_KEY || 'sk_d60dcaf45330eb7ef068881a463be077c07d030640819950';
const OUTPUT_DIR = path.join(__dirname, 'public', 'sounds');
const API_URL    = 'https://api.elevenlabs.io/v1/sound-generation';
// ──────────────────────────────────────────────────────────────────

/**
 * SOUND PROMPTS — calibrados con principios de diseño sonoro:
 *
 * TRADE_OPEN / TRADE_CLOSE:
 *   Referencia: UI sounds de Cyberpunk 2077 (CD Projekt Red).
 *   Principio: "readability over realism" — cortos, sin reverb,
 *   sin decoración. El trader los escucha 50 veces al día.
 *
 * WIN_CLOSE:
 *   Referencia: Mark Mangini (Blade Runner 2049) — "stasis is death".
 *   El sub bass (60Hz) entra 40ms antes que el chime (5kHz).
 *   El movimiento entre capas genera la sensación de "resolución".
 *
 * LOSS_CLOSE:
 *   Referencia: Zimmer/Wallfisch (BR2049) — el CS-80 con decay largo.
 *   NO es un error. Es un escudo protector. Decay con bloom, no corte.
 *   Dominante en 80-200Hz para que "se sienta" más que se escuche.
 *
 * STREAK_* (vocoder announcer):
 *   Referencia: Dota 2 official announcer kill sequence.
 *   Cadencia staccato para streaks 1-4, peso dramático para 5+.
 *   Vocoder sintético, no voz humana — identidad cybernética.
 */

const SOUNDS = [
  {
    id: 'TRADE_OPEN',
    prompt: 'Sharp synthetic digital tick, 80 milliseconds, 2800Hz clean tone with subtle 18Hz LFO amplitude modulation, sci-fi terminal data injection, mono, no reverb, cyberpunk interface click',
    duration_seconds: 0.5,
    prompt_influence: 0.85,
  },
  {
    id: 'TRADE_CLOSE',
    prompt: 'Fast mechanical zip whoosh, 120 milliseconds, tight clean tail, no resonance decay, HFT trading terminal order confirmation, sci-fi dystopian interface',
    duration_seconds: 0.5,
    prompt_influence: 0.80,
  },
  {
    id: 'WIN_CLOSE',
    prompt: 'Sub bass sweep rising from 60Hz to 120Hz over 200 milliseconds, then bright glass bell chime at 5000Hz layered on top for remaining 300 milliseconds, total 500ms, victory resolution, Blade Runner 2049 aesthetic, organic movement',
    duration_seconds: 0.6,
    prompt_influence: 0.80,
  },
  {
    id: 'LOSS_CLOSE',
    prompt: 'Heavy muffled metallic shield impact thud, dominant frequencies 80 to 200Hz, 300 milliseconds with slow bloom decay tail, protective not alarming, institutional HFT risk management, low end weight, no high frequency harshness',
    duration_seconds: 0.5,
    prompt_influence: 0.85,
  },
  {
    id: 'STREAK_first_blood',
    prompt: 'Robotic vocoder synthetic voice announcing "First Blood", short declarative, cyberpunk AI announcer, dry no reverb, Night City synthetic voice, crisp',
    duration_seconds: 1.0,
    prompt_influence: 0.90,
  },
  {
    id: 'STREAK_double_print',
    prompt: 'Robotic vocoder synthetic voice announcing "Double Kill", urgent staccato cadence, cyberpunk electronic announcer, slight digital distortion, HFT terminal',
    duration_seconds: 0.9,
    prompt_influence: 0.90,
  },
  {
    id: 'STREAK_killing_spree',
    prompt: 'Robotic vocoder synthetic voice announcing "Killing Spree", escalating aggressive tone, Dota 2 style announcer, electronic processing, cyberpunk game terminal',
    duration_seconds: 1.2,
    prompt_influence: 0.90,
  },
  {
    id: 'STREAK_godlike',
    prompt: 'Deep reverberant vocoder synthetic voice announcing "Godlike", slow dramatic heavy tempo, transcendent AI oracle, Blade Runner 2049 synthetic announcer, maximum weight and authority, cathedral reverb',
    duration_seconds: 2.0,
    prompt_influence: 0.92,
  },
];

// ─── HELPERS ──────────────────────────────────────────────────────

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function formatBytes(bytes) {
  if (bytes < 1024) return `${bytes}B`;
  return `${(bytes / 1024).toFixed(1)}KB`;
}

async function generateSound(sound) {
  const outPath = path.join(OUTPUT_DIR, `${sound.id}.mp3`);

  const res = await fetch(API_URL, {
    method: 'POST',
    headers: {
      'xi-api-key': API_KEY,
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({
      text:              sound.prompt,
      duration_seconds:  sound.duration_seconds,
      prompt_influence:  sound.prompt_influence,
      output_format:     'mp3_44100_128',
    }),
  });

  if (!res.ok) {
    const err = await res.text().catch(() => res.statusText);
    throw new Error(`HTTP ${res.status}: ${err}`);
  }

  const writer = createWriteStream(outPath);
  await pipeline(Readable.fromWeb(res.body), writer);

  const { size } = (await import('fs')).statSync(outPath);
  return size;
}

// ─── MAIN ─────────────────────────────────────────────────────────

console.log('\\n👻  GENGAR OS — Sound Generator');
console.log('━'.repeat(48));
console.log(`📁  Output: ${OUTPUT_DIR}`);
console.log(`🔑  Key: ${API_KEY.slice(0, 8)}...${API_KEY.slice(-4)}`);
console.log('━'.repeat(48) + '\\n');

mkdirSync(OUTPUT_DIR, { recursive: true });

let ok = 0;
let fail = 0;

for (const sound of SOUNDS) {
  const outPath = path.join(OUTPUT_DIR, `${sound.id}.mp3`);

  if (existsSync(outPath)) {
    const { size } = (await import('fs')).statSync(outPath);
    console.log(`  ⏭   ${sound.id}.mp3  [already exists, ${formatBytes(size)}]`);
    ok++;
    continue;
  }

  process.stdout.write(`  ⏳  ${sound.id}.mp3  (${sound.duration_seconds}s)...`);

  try {
    const size = await generateSound(sound);
    console.log(`  ✓  [${formatBytes(size)}]`);
    ok++;
  } catch (err) {
    console.log(`  ✗  FAILED: ${err.message}`);
    fail++;
  }

  // Rate limit: ElevenLabs recomienda 500ms entre requests
  await sleep(600);
}

console.log('\\n' + '━'.repeat(48));
console.log(`✅  ${ok}/${SOUNDS.length} sounds generated`);
if (fail > 0) {
  console.log(`❌  ${fail} failed — re-run to retry (ya existentes se saltean)`);
}
console.log('\\nPróximo paso:');
console.log('  En Claude Code: "Implementa el SoundEngineProvider usando los');
console.log('  archivos en /public/sounds/ con use-sound hook"');
console.log('━'.repeat(48) + '\\n');
