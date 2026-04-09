'use client';
import { useEffect, useState } from 'react';

const RAIN_CHARS = '01アイウエオカキクケコサシスセソタチツテトナニヌネノ$#@%&';

export default function MiniRain({ cols = 6, rows = 6 }: { cols?: number; rows?: number }) {
  const [grid, setGrid] = useState<string[][]>(() =>
    Array.from({ length: rows }, () => Array.from({ length: cols }, () => '0'))
  );
  const [bright, setBright] = useState<number[]>(() => Array.from({ length: cols }, () => 0));

  useEffect(() => {
    setGrid(Array.from({ length: rows }, () =>
      Array.from({ length: cols }, () => RAIN_CHARS[Math.floor(Math.random() * RAIN_CHARS.length)])
    ));
    setBright(Array.from({ length: cols }, () => Math.floor(Math.random() * rows)));
    const id = setInterval(() => {
      setGrid(prev => prev.map(row =>
        row.map(() => RAIN_CHARS[Math.floor(Math.random() * RAIN_CHARS.length)])
      ));
      setBright(prev => prev.map(b => (b + 1) % rows));
    }, 120);
    return () => clearInterval(id);
  }, [rows, cols]);

  return (
    <div className="flex gap-0.5 select-none" style={{ fontFamily: 'monospace', fontSize: '7px', lineHeight: '10px' }}>
      {Array.from({ length: cols }).map((_, c) => (
        <div key={c} className="flex flex-col">
          {Array.from({ length: rows }).map((_, r) => (
            <span
              key={r}
              style={{
                color: r === bright[c] ? '#00FF41' : r === (bright[c] - 1 + rows) % rows ? '#00CC33' : '#003300',
                textShadow: r === bright[c] ? '0 0 4px #00FF41' : 'none',
              }}
            >
              {grid[r][c]}
            </span>
          ))}
        </div>
      ))}
    </div>
  );
}
