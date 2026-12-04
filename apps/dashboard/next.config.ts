import type { NextConfig } from "next";

// Standalone output so the dashboard image can run `node server.js` (addendum §2).
const nextConfig: NextConfig = { output: "standalone" };

export default nextConfig;