import type { Metadata, Viewport } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import "./globals.css";

const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});


export const metadata: Metadata = {
  title: "Text2SQL Workspace — AI Natural Language Query Engine",
  description: "A collection of ready-to-use natural language to SQL queries powered by Google Gemini AI.",
};

export const viewport: Viewport = {
  themeColor: "#141413",
  colorScheme: "dark",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html
      lang="en"
      data-theme="claude"
      data-mode="dark"
      className={`${geistSans.variable} ${geistMono.variable} h-full antialiased`}
    >
      <body className="min-h-full flex flex-col bg-[#141413] text-[#f3f3ee]">
        <a href="#main" className="skip-link">
          Skip to Main Content
        </a>
        {children}
      </body>
    </html>
  );
}

