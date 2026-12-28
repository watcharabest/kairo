import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  async redirects() {
    return [
      {
        source: "/monitor",
        destination: "/office",
        permanent: false,
      },
      {
        source: "/picks",
        destination: "/desk",
        permanent: false,
      },
    ];
  },
};

export default nextConfig;
