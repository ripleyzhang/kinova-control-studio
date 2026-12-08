import { FR5_PROFILE } from "@/lib/robot-config";
import type { Metadata } from "next";
import { ThemeProvider } from "@/components/theme-provider";
import "./globals.css";

export const metadata: Metadata = {
  title: `${FR5_PROFILE.modelName} Control Studio`,
  description: `${FR5_PROFILE.modelName} V6 kinematic workspace`,
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body><ThemeProvider>{children}</ThemeProvider></body>
    </html>
  );
}
