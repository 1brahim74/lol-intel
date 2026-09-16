import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  /* config options here */
  // Emit a traced, self-contained server at .next/standalone so the runtime
  // image can ship that instead of the whole node_modules tree.
  output: "standalone",
};

export default nextConfig;
