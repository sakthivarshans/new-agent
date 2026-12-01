import type { Metadata, Viewport } from "next";
import "./globals.css";

export const metadata: Metadata = { title: "Extractor - PDF to CSV agents", description: "Agentic PDF extraction and CSV conversion" };
export const viewport: Viewport = { width: "device-width", initialScale: 1 };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="font-sans">{children}</body>
    </html>
  );
}
