import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Football Analyst Agent",
  description: "Verified, evidence-cited analysis of the FIFA World Cup 2022. Data: StatsBomb.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
