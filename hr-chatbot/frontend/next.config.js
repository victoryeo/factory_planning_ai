const backendUrl =
  process.env.BACKEND_URL ||
  `http://${process.env.BACKEND_HOST || "localhost"}:${process.env.BACKEND_PORT_NO || 8001}`;

/** @type {import('next').NextConfig} */
const nextConfig = {
  async rewrites() {
    return [
      {
        source: "/backend/:path*",
        destination: `${backendUrl}/:path*`,
      },
    ];
  },
};

module.exports = nextConfig;
