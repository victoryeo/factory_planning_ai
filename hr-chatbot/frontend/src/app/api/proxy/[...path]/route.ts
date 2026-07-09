import { NextRequest } from 'next/server';

const BACKEND_URL =
  process.env.BACKEND_URL ||
  `http://${process.env.BACKEND_HOST || '127.0.0.1'}:${process.env.BACKEND_PORT_NO || 7001}`;
const PROXY_TIMEOUT_MS = parseInt(process.env.PROXY_TIMEOUT_MS || '120000', 10);

async function handler(request: NextRequest, { params }: { params: { path: string[] } }) {
  const path = params.path.join('/');
  const url = `${BACKEND_URL}/${path}`;

  const headers = new Headers(request.headers);
  headers.delete('host');

  const body = request.method === 'GET' || request.method === 'HEAD'
    ? undefined
    : await request.text();

  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), PROXY_TIMEOUT_MS);

  try {
    const response = await fetch(url, {
      method: request.method,
      headers,
      body,
      signal: controller.signal,
    });

    return new Response(response.body, {
      status: response.status,
      statusText: response.statusText,
      headers: {
        'Content-Type': response.headers.get('Content-Type') || 'application/json',
      },
    });
  } catch (error) {
    if (error instanceof Error && error.name === 'AbortError') {
      return new Response(
        JSON.stringify({ detail: 'Request timed out' }),
        { status: 504, headers: { 'Content-Type': 'application/json' } },
      );
    }
    return new Response(
      JSON.stringify({ detail: 'Proxy error' }),
      { status: 502, headers: { 'Content-Type': 'application/json' } },
    );
  } finally {
    clearTimeout(timeout);
  }
}

export const GET = handler;
export const POST = handler;
export const PUT = handler;
export const DELETE = handler;
export const PATCH = handler;
