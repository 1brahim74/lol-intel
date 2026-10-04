import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  poweredByHeader: false,
  // Emit a traced, self-contained server at .next/standalone so the runtime
  // image can ship that instead of the whole node_modules tree.
  output: "standalone",
};

export default nextConfig;
