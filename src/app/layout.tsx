import type { Metadata } from "next";
import { Inter, JetBrains_Mono, Space_Grotesk } from "next/font/google";
import "./globals.css";
import { NavBar } from "@/components/NavBar";

const inter = Inter({
  subsets: ["latin"],
  variable: "--font-inter",
  display: "swap",
});

const spaceGrotesk = Space_Grotesk({
  subsets: ["latin"],
  variable: "--font-space-grotesk",
  weight: ["500", "600", "700"],
  display: "swap",
});

const jetbrainsMono = JetBrains_Mono({
  subsets: ["latin"],
  variable: "--font-jetbrains-mono",
  weight: ["400", "500", "600"],
  display: "swap",
});

export const metadata: Metadata = {
  title: "semcache: Four-Layer LLM Cache and Latency Workbench",
  description:
    "Evaluate Exact, Entity-Safe Semantic, Embedding, and Prefix caches. Compare Naive vs Guarded poisoning defense, sweep cosine thresholds, and inspect TTFT/TPOT latency waterfalls.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html
      lang="en"
      className={`${inter.variable} ${spaceGrotesk.variable} ${jetbrainsMono.variable}`}
    >
      <body className="min-h-screen bg-[#0D1117] text-[#E6EDF3] antialiased">
        <a
          href="#main-content"
          className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:rounded focus:bg-[#38BDF8] focus:px-3 focus:py-2 focus:text-sm focus:font-medium focus:text-[#0D1117]"
        >
          Skip to main content
        </a>
        <div className="flex min-h-screen flex-col">
          <NavBar />
          <main
            id="main-content"
            className="mx-auto w-full max-w-[1440px] flex-1 px-4 py-6 sm:px-6 lg:px-8"
          >
            {children}
          </main>
          <footer className="border-t border-[#21262D] py-4">
            <div className="mx-auto flex w-full max-w-[1440px] flex-wrap items-center justify-between gap-2 px-4 text-xs text-[#9BA3AF] sm:px-6 lg:px-8">
              <span>semcache telemetry workbench. Deterministic local embedding engine (384-dim).</span>
              <span className="font-mono-num">Measured server lookup vs modeled provider TTFT/TPOT</span>
            </div>
          </footer>
        </div>
      </body>
    </html>
  );
}
