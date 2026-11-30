import type { Metadata, Viewport } from "next";
import { Host_Grotesk, Atkinson_Hyperlegible_Mono } from "next/font/google";
import "./globals.css";

// Console theme: Host Grotesk for what a person reads, Atkinson Hyperlegible Mono for what the machine wrote
const hostGrotesk = Host_Grotesk({
  variable: "--font-host-grotesk",
  weight: ["400", "500"],
  subsets: ["latin"],
  display: "swap",
});

const atkinsonMono = Atkinson_Hyperlegible_Mono({
  variable: "--font-atkinson-mono",
  weight: ["400", "500"],
  subsets: ["latin"],
  display: "swap",
});

export const metadata: Metadata = {
  title: "Text2SQL Workspace — AI Natural Language Query Engine",
  description: "Ask questions about a database in plain English; Google Gemini writes read-only SQL for PostgreSQL and the app runs it.",
};

// theme-color is a meta value, not CSS: the hex equivalent of --color-paper
export const viewport: Viewport = {
  themeColor: "#1a1d21",
  colorScheme: "dark",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className={`${hostGrotesk.variable} ${atkinsonMono.variable} h-full antialiased`}>
      <body className="min-h-full flex flex-col bg-paper text-ink">
        <a href="#main" className="skip-link">
          Skip to Main Content
        </a>
        {children}
      </body>
    </html>
  );
}
