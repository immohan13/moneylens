import "./globals.css";
import type { Metadata } from "next";
import localFont from "next/font/local";

// Inter 4.1, unmodified, SIL Open Font License 1.1 (public/licenses/Inter-OFL.txt). Served by the app, so no font CDN is contacted.
const inter = localFont({ src: "./fonts/InterVariable.woff2", weight: "100 900", variable: "--font-inter", display: "swap" });

export const metadata: Metadata = {
  title: process.env.NEXT_PUBLIC_DEMO ? "Money Lens demo" : "Money Lens",
  description: "Holdings with AI insights from earnings transcripts, annual reports and news",
};

// Focus outlines are for keyboard use: hide them after a click or tap, and bring them back on the next key press.
const focusScript = `(function(d){addEventListener("pointerdown",function(){d.setAttribute("data-pointer","")},true);addEventListener("keydown",function(e){if(!e.ctrlKey&&!e.metaKey&&!e.altKey)d.removeAttribute("data-pointer")},true)})(document.documentElement)`;

// Applies the saved theme before first paint so dark mode doesn't flash light.
const themeScript = `try{if(localStorage.getItem("theme")==="dark")document.documentElement.classList.add("dark")}catch(e){}`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={inter.variable} suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeScript }} />
        <script dangerouslySetInnerHTML={{ __html: focusScript }} />
      </head>
      <body>
        {process.env.NEXT_PUBLIC_DEMO && <div className="bg-amber-100 px-4 py-1.5 text-center text-xs font-semibold text-amber-900">Demo with sample data</div>}
        <main className="wrap">{children}</main>
      </body>
    </html>
  );
}
