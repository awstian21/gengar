/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  async rewrites() {
    return [
      // Proxy REST API calls to bot server
      {
        source: '/bot/:path*',
        destination: 'http://localhost:8080/:path*',
      },
      {
        source: '/engine/:path*',
        destination: 'http://localhost:8000/:path*',
      },
    ];
  },
  // WebSocket proxy via custom server isn't needed — handled by the WS hook
  // pointing to ws://localhost:8080/ws directly. The rewrites above handle REST.
};
export default nextConfig;
