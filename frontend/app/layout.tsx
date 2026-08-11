import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Intraday Notifications",
  description: "Create operational notification rules and evaluate intraday events.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
