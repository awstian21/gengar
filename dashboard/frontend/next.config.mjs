/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  async rewrites() {
    return [
      // Proxy REST API calls to gengar-pro compat layer (port 8000)
      {
        source: '/bot/:path*',
        destination: 'http://localhost:8000/:path*',
      },
      {
        source: '/engine/:path*',
        destination: 'http://localhost:8000/:path*',
      },
    ];
  },
};
export default nextConfig;
