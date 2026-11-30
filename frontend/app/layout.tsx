import type { Metadata } from "next";
import { AppShell } from "@/components/app-shell";
import "leaflet/dist/leaflet.css";
import "./globals.css";

export const metadata: Metadata = {
  title: "GREEN SHIELD | Urban Heat Intelligence",
  description:
    "Explore Hyderabad's satellite-derived urban heat, land cover, susceptibility and cooling screening products.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className="h-full antialiased">
      <body className="min-h-full">
        <AppShell>{children}</AppShell>
      </body>
    </html>
  );
}
