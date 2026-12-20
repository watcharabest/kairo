import type { Metadata, Viewport } from "next";
import { IBM_Plex_Sans_Thai, JetBrains_Mono } from "next/font/google";
import { AppShell } from "@/components/AppShell";
import { AmbientBackground } from "@/components/AmbientBackground";
import { TerminalAudioProvider } from "@/components/audio";
import { MotionProvider } from "@/components/motion";
import { THEME_STORAGE_KEY, ThemeProvider } from "@/components/theme";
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
  title: "Kairo — US Equities Conviction Desk",
  description:
    "US Equities Spot LONG Conviction Desk for Dime! USD/FCD swing trading, autonomous telemetry, and strict 1-slot risk governance.",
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
  themeColor: [
    { media: "(prefers-color-scheme: dark)", color: "#09090B" },
    { media: "(prefers-color-scheme: light)", color: "#F8F6F1" },
  ],
};

const THEME_INIT_SCRIPT = `(function(){try{var t=window.localStorage.getItem(${JSON.stringify(THEME_STORAGE_KEY)});var mode=(t==="light"||t==="dark")?t:"dark";var r=document.documentElement;r.setAttribute("data-theme",mode);r.classList.remove("dark","light");r.classList.add(mode);r.style.colorScheme=mode;var m=document.querySelector('meta[name="theme-color"]');if(m){m.setAttribute("content",mode==="light"?"#F8F6F1":"#09090B");}}catch(e){}})();`;

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html
      lang="th"
      data-theme="dark"
      suppressHydrationWarning
      className={`${sansThai.variable} ${jetbrainsMono.variable} dark`}
      style={{ colorScheme: "dark" }}
    >
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_INIT_SCRIPT }} />
      </head>
      <body className="bg-kairo-canvas text-kairo-ink min-h-screen antialiased">
        <ThemeProvider>
          <AmbientBackground />
          <div className="relative z-10 min-h-screen bg-transparent">
            <MotionProvider>
              <TerminalAudioProvider>
                <AppShell>{children}</AppShell>
              </TerminalAudioProvider>
            </MotionProvider>
          </div>
        </ThemeProvider>
      </body>
    </html>
  );
}
