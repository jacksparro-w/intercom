import type { Metadata } from "next";
import "./globals.css";
import { AppProviders } from "@/components/providers/AppProviders";

export const metadata: Metadata = {
  title: "Sagittariuz Connect — Enterprise Internal Communication",
  description:
    "Secure internal messaging, channels, meetings, stories, files, and collaboration platform for Sagittariuz employees.",
};

const FOUC_COLOR_SCHEME_SCRIPT = `
try {
  var m = document.querySelector('meta[name="color-scheme"]');
  if (m) m.content = localStorage.getItem("color-scheme") ?? "light dark";
} catch (e) {}
`;

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        <meta name="color-scheme" content="light dark" />
        <script
          dangerouslySetInnerHTML={{ __html: FOUC_COLOR_SCHEME_SCRIPT }}
        />
      </head>
      <body className="min-h-dvh bg-canvas text-ink antialiased">
        <AppProviders>{children}</AppProviders>
      </body>
    </html>
  );
}
