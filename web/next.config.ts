import type { NextConfig } from "next";

// Static export: served by nginx on Cloud Run behind Firebase Hosting (see Dockerfile).
const nextConfig: NextConfig = {
  output: "export",
  trailingSlash: true,
  images: { unoptimized: true },
  reactStrictMode: true,
  // Pin the workspace root (a stray lockfile in the home directory would otherwise be picked up).
  turbopack: { root: process.cwd() },
};

export default nextConfig;
