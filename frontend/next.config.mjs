// @ts-check
/** @type {import("next").NextConfig} */
const config = {
  experimental: {
    // OSINT report can wait on SearXNG; default rewrite proxy is 30s.
    proxyTimeout: 120_000,
    agentUpgrade: "security",
  },
  async rewrites() {
    return {
      fallback: [
        {
          source: "/api/:path*",
          destination: `${process.env.API_INTERNAL_URL || "http://api:8000"}/api/:path*`,
        },
      ],
    };
  },
};
export default config;
