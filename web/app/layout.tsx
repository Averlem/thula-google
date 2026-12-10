import type { Metadata, Viewport } from "next";
import { Abhaya_Libre, Noto_Sans, Noto_Sans_Sinhala, Noto_Sans_Tamil, Noto_Serif_Tamil } from "next/font/google";
import "./globals.css";
import { Providers } from "@/components/Providers";
import { Shell } from "@/components/Shell";

const noto = Noto_Sans({ subsets: ["latin"], variable: "--font-noto-sans", display: "swap" });
const sinhala = Noto_Sans_Sinhala({ subsets: ["sinhala"], variable: "--font-noto-sinhala", display: "swap", weight: ["400", "600"] });
// Display faces: Abhaya Libre (a Sinhala/Latin serif with a classic letterpress feel) and Noto Serif Tamil.
const abhaya = Abhaya_Libre({ subsets: ["latin", "sinhala"], variable: "--font-abhaya", display: "swap", weight: ["500", "700", "800"] });
const serifTamil = Noto_Serif_Tamil({ subsets: ["tamil"], variable: "--font-noto-serif-tamil", display: "swap", weight: ["600", "700"] });
const tamil = Noto_Sans_Tamil({ subsets: ["tamil"], variable: "--font-noto-tamil", display: "swap", weight: ["400", "600"] });

export const metadata: Metadata = {
  title: "Thula · තුලා · துலா",
  description: "Fair, explainable teacher placement. AI proposes; the Transfer Board decides.",
  manifest: "/manifest.webmanifest",
  icons: { icon: "/icon.svg" },
};

export const viewport: Viewport = { themeColor: "#7a2522", width: "device-width", initialScale: 1 };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${noto.variable} ${sinhala.variable} ${tamil.variable} ${abhaya.variable} ${serifTamil.variable}`}>
      <body className="flex min-h-screen flex-col font-sans antialiased">
        <Providers>
          <Shell>{children}</Shell>
        </Providers>
      </body>
    </html>
  );
}
