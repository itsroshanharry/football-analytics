/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  // A static export: `faa api serve` serves frontend/out on the same origin as the API,
  // so there is one server and no cross-origin requests.
  output: "export",
  // A separate build folder lets `next dev` run beside a build without clobbering it.
  distDir: process.env.NEXT_DIST_DIR || ".next",
};
export default nextConfig;
