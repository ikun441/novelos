import { randomUUID } from "node:crypto";
import type { NextConfig } from "next";
import { PHASE_DEVELOPMENT_SERVER } from "next/constants";
import { version } from "./package.json";

const backendURL = (process.env.NOVELOS_API_URL ?? "http://127.0.0.1:8787").replace(/\/+$/, "");

const nextConfig = (phase: string): NextConfig => ({
  generateBuildId: () => `${version}-${randomUUID()}`,
  distDir: phase === PHASE_DEVELOPMENT_SERVER ? ".next-dev" : ".next",
  outputFileTracingRoot: process.cwd(),
  devIndicators: false,
  async rewrites() {
    return [
      {
        source: "/api/:path*",
        destination: `${backendURL}/api/:path*`,
      },
    ];
  },
});

export default nextConfig;
