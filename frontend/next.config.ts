import type { NextConfig } from "next";

const isProd = process.env.NODE_ENV === "production";
const rawApiBase = (process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8000").trim();
let apiOrigin = "http://127.0.0.1:8000";
try {
  apiOrigin = new URL(rawApiBase).origin;
} catch {
  apiOrigin = "http://127.0.0.1:8000";
}

const connectSources = isProd
  ? `'self' ${apiOrigin}`
  : `'self' ${apiOrigin} http://127.0.0.1:8000 http://localhost:8000 ws://127.0.0.1:3000 ws://localhost:3000`;

const scriptSources = isProd
  ? "'self' 'unsafe-inline'"
  : "'self' 'unsafe-inline' 'unsafe-eval'";

const contentSecurityPolicy = [
  "default-src 'self'",
  `script-src ${scriptSources}`,
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "font-src 'self' data:",
  `connect-src ${connectSources}`,
  "frame-ancestors 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "object-src 'none'",
].join("; ");

const baseSecurityHeaders = [
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=(), payment=()" },
  { key: "Content-Security-Policy", value: contentSecurityPolicy },
];

if (isProd && process.env.NEXT_PUBLIC_ENABLE_HSTS === "true") {
  baseSecurityHeaders.push({
    key: "Strict-Transport-Security",
    value: "max-age=31536000; includeSubDomains",
  });
}

const nextConfig: NextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  async headers() {
    return [
      {
        source: "/:path*",
        headers: baseSecurityHeaders,
      },
    ];
  },
};

export default nextConfig;
