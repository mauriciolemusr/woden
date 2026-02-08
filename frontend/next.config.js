/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  // Local-only app — no standalone output needed
  transpilePackages: ['react-markdown'],
  env: {
    NEXT_PUBLIC_WS_URL: process.env.NEXT_PUBLIC_WS_URL || 'ws://localhost:8765/ws',
  },
};

module.exports = nextConfig;
