import type { Metadata, Viewport } from "next";
import { IBM_Plex_Sans_Thai, JetBrains_Mono } from "next/font/google";
import { AppShell } from "@/components/AppShell";
import { AmbientBackground } from "@/components/AmbientBackground";
import { TerminalAudioProvider } from "@/components/audio";
import { MotionProvider } from "@/components/motion";
import "./globals.css";

const sansThai = IBM_Plex_Sans_Thai({
  subsets: ["thai", "latin"],
  weight: ["400", "500", "600", "700"],
  variable: "--font-sans",
  display: "swap",
});

const jetbrainsMono = JetBrains_Mono({
  subsets: ["latin"],
  weight: ["500", "600"],
  variable: "--font-mono",
  display: "swap",
});

export const metadata: Metadata = {
  title: "Kairo — 24/7 Autonomous Quantitative Operations",
  description:
    "24/7 living top-down operations center for US Stocks & Crypto autonomous signal telemetry, glass-box formula tracing, and paper ledger risk governance.",
  appleWebApp: {
    capable: true,
    statusBarStyle: "black-translucent",
    title: "Kairo",
  },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  themeColor: "#050914",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html
      lang="th"
      suppressHydrationWarning
      className={`${sansThai.variable} ${jetbrainsMono.variable} dark`}
      style={{ colorScheme: "dark" }}
    >
      <body className="bg-terminal-canvas min-h-screen text-[#FAFAFA] antialiased selection:bg-zinc-700 selection:text-white">
        <AmbientBackground />
        <div className="relative z-10 min-h-screen bg-transparent">
          <MotionProvider>
            <TerminalAudioProvider>
              <AppShell>{children}</AppShell>
            </TerminalAudioProvider>
          </MotionProvider>
        </div>
      </body>
    </html>
  );
}
