/**
 * Server build (Vercel): pages are static and read public/data; /api/assistant runs as a serverless function.
 * The original fully offline demo is web/index.html.
 */
const nextConfig = {
  trailingSlash: true,
  images: { unoptimized: true },
  reactStrictMode: true,
  // pages folded into others to keep the product focused (old links keep working)
  async redirects() {
    return [
      { source: "/proof/", destination: "/validation/", permanent: false },
      { source: "/banks/", destination: "/forecast/", permanent: false },
      { source: "/passes/", destination: "/map/", permanent: false },
      { source: "/why/", destination: "/methods/", permanent: false },
    ];
  },
};
export default nextConfig;
