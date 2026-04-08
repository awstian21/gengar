import { NextResponse } from 'next/server';

const WALLET = '0x76622FF6E56d831337c781305772004440980B03';

export async function GET() {
  try {
    const r = await fetch(
      `https://data-api.polymarket.com/positions?user=${WALLET}&limit=100`,
      { next: { revalidate: 0 } }
    );
    if (!r.ok) return NextResponse.json([], { status: 200 });
    const data = await r.json();
    return NextResponse.json(data);
  } catch {
    return NextResponse.json([], { status: 200 });
  }
}
