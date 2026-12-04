/** The hub serves this app as static files at /app: there is no Node server at run time. */
const nextConfig = {
  output: "export",
  basePath: "/app",
  trailingSlash: true,
  images: { unoptimized: true },
  reactStrictMode: true,
};
export default nextConfig;
