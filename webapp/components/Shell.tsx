"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode, SVGProps } from "react";
import { useEffect, useRef, useState } from "react";
import { useNow, useRiver } from "@/lib/data";
import { fmtDate } from "@/lib/format";
import { nextPass } from "@/lib/schedule";
import {
  IconBell, IconBook, IconChat, IconCheck, IconGrid, IconMap, IconMenu,
  IconShield, IconTrend, IconUsers, IconX, Mark,
} from "./Icons";

interface NavTab {
  href: string;
  label: string;
  sub: string;
  icon: (p: SVGProps<SVGSVGElement>) => ReactNode;
  ai?: boolean;
}

const MAIN: NavTab[] = [
  { href: "/", label: "Overview", sub: "Corridor & summary", icon: IconGrid },
  { href: "/map/", label: "Map", sub: "2D, 3D & swipe", icon: IconMap },
  { href: "/forecast/", label: "Forecast", sub: "ML risk & river outlook", icon: IconTrend, ai: true },
  { href: "/plan/", label: "Plan", sub: "Crews & shelter", icon: IconUsers },
  { href: "/embankments/", label: "Embankments", sub: "Setback & InSAR guard", icon: IconShield },
  { href: "/validation/", label: "Evidence", sub: "Back-tests & checks", icon: IconCheck },
  { href: "/assistant/", label: "Ask", sub: "Bangla / English AI", icon: IconChat, ai: true },
];
const MORE: NavTab[] = [
  { href: "/alerts/", label: "Alerts", sub: "Bangla and English SMS", icon: IconBell },
  { href: "/methods/", label: "Methods & data", sub: "How every number is made", icon: IconBook },
  { href: "/docs/", label: "Docs & pitch", sub: "Pitch deck, architecture, live KPIs", icon: IconGrid },
];
export const TABS: NavTab[] = [...MAIN, ...MORE];

function countdown(days: number): string {
  const s = Math.max(0, Math.round(days * 86400));
  const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
  return d > 0 ? `${d}d ${h}h ${String(m).padStart(2, "0")}m` : `${h}h ${String(m).padStart(2, "0")}m ${String(sec).padStart(2, "0")}s`;
}

function LiveStatus({ compact = false }: { compact?: boolean }) {
  const { data } = useRiver();
  const now = useNow(1000);
  if (!data) return <div className="live" style={compact ? { display: "flex" } : undefined}><span className="live-text">Loading radar data…</span></div>;
  const m = data.manifest;
  const last = m.passes[m.passes.length - 1].date;
  const next = nextPass(m, now);
  return (
    <div className="live" style={compact ? { display: "flex", whiteSpace: "normal" } : undefined}
      title="NISAR repeats this track every 12 days; the next date is the expected pass, not yet observed">
      <span className="pulse-dot" />
      <span className="live-text">Data to <b>{fmtDate(last, true)}</b>{next && <> · next NISAR pass in <b className="num">{countdown(next.daysAway)}</b></>}</span>
    </div>
  );
}

export default function Shell({ children }: { children: ReactNode }) {
  const path = usePathname() || "/";
  const [moreOpen, setMoreOpen] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const moreRef = useRef<HTMLDivElement>(null);

  const norm = (p: string) => (p.endsWith("/") ? p : p + "/");
  const isActive = (href: string) => (href === "/" ? norm(path) === "/" : norm(path).startsWith(href));
  const moreActive = MORE.some((t) => isActive(t.href));
  const drawerHighlight = !MAIN.slice(0, 4).some((t) => isActive(t.href));

  // Close menus on route change
  useEffect(() => {
    setMoreOpen(false);
    setDrawerOpen(false);
  }, [path]);

  // Click-outside and Escape for More popover and mobile drawer
  useEffect(() => {
    const onDown = (e: MouseEvent) => {
      if (moreRef.current && !moreRef.current.contains(e.target as Node)) setMoreOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") { setMoreOpen(false); setDrawerOpen(false); }
    };
    document.addEventListener("mousedown", onDown);
    window.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("mousedown", onDown); window.removeEventListener("keydown", onKey); };
  }, []);

  return (
    <>
      <header className="header">
        <div className="header-row">
          <Link href="/" className="brand" aria-label="NodiNajar home">
            <Mark />
            <div>
              <h1>NodiNajar<span lang="bn">নদীনজর</span></h1>
              <p>Riverbank early warning · Jamuna, Bangladesh</p>
            </div>
          </Link>
          <div className="header-spacer" />
          <nav className="nav" aria-label="Sections">
            {MAIN.map(({ href, label, icon: I, ai }) => (
              <Link key={href} href={href} className={isActive(href) ? "active" : undefined} aria-current={isActive(href) ? "page" : undefined}>
                <I /> {label} {ai && <span className="ai">AI</span>}
              </Link>
            ))}
            <div className="more" ref={moreRef}>
              <button type="button" className={`nav-more-btn${moreActive ? " active" : ""}`}
                aria-expanded={moreOpen} aria-haspopup="true" onClick={() => setMoreOpen((v) => !v)}>
                More ▾
              </button>
              {moreOpen && (
                <div className="more-menu" role="menu">
                  {MORE.map(({ href, label, sub, icon: I }) => (
                    <Link key={href} href={href} role="menuitem" className={isActive(href) ? "active" : undefined} onClick={() => setMoreOpen(false)}>
                      <span className="ico"><I /></span>
                      <span>{label}<small>{sub}</small></span>
                    </Link>
                  ))}
                </div>
              )}
            </div>
          </nav>
          <div className="header-spacer" />
          <LiveStatus />
          <span className="badge" title="NISAR science data is provisional (validated at a limited set of sites)">NISAR · PROVISIONAL</span>
        </div>
      </header>

      <div id="main-content" style={{ display: "contents" }}>
        {children}
      </div>

      <nav className="mobile-nav" aria-label="Sections (mobile)">
        {MAIN.slice(0, 4).map(({ href, label, icon: I }) => (
          <Link key={href} href={href} className={isActive(href) ? "active" : undefined} aria-current={isActive(href) ? "page" : undefined}>
            <I /><span>{label}</span>
          </Link>
        ))}
        <button type="button" className={drawerOpen || drawerHighlight ? "active" : undefined}
          aria-expanded={drawerOpen} aria-label="All sections menu" onClick={() => setDrawerOpen((v) => !v)}>
          <IconMenu /><span>All</span>
        </button>
      </nav>

      {drawerOpen && (
        <div className="mobile-drawer-backdrop" onClick={() => setDrawerOpen(false)} role="dialog" aria-modal="true" aria-label="All sections">
          <div className="mobile-drawer" onClick={(e) => e.stopPropagation()}>
            <div className="mobile-drawer-handle" />
            <div className="mobile-drawer-head">
              <strong>NodiNajar <span lang="bn" style={{ color: "var(--monsoon)", fontFamily: "Hind Siliguri, var(--font)" }}>নদীনজর</span></strong>
              <button type="button" className="btn sm ghost" onClick={() => setDrawerOpen(false)} aria-label="Close menu"><IconX /></button>
            </div>
            <div className="mobile-drawer-grid">
              {TABS.map(({ href, label, sub, icon: I, ai }) => (
                <Link key={href} href={href} className={`mobile-drawer-link${isActive(href) ? " active" : ""}`} onClick={() => setDrawerOpen(false)}>
                  <span className="ico"><I /></span>
                  <span style={{ minWidth: 0 }}>
                    <span style={{ display: "flex", alignItems: "center", gap: 6 }}>
                      {label}
                      {ai && <span className="ai" style={{ fontSize: 9, fontWeight: 800, padding: "1px 5px", borderRadius: 5, background: "linear-gradient(135deg, #0f7c8c, #7356d0)", color: "#fff" }}>AI</span>}
                    </span>
                    <small>{sub}</small>
                  </span>
                </Link>
              ))}
            </div>
            <div className="mobile-drawer-status">
              <LiveStatus compact />
              <span className="badge">NISAR · PROVISIONAL</span>
            </div>
          </div>
        </div>
      )}
    </>
  );
}

export function Footer() {
  return (
    <footer className="footer">
      Radar: NASA-ISRO NISAR L2 GCOV (provisional) via NASA ASF DAAC · Homes: Overture Maps (OpenStreetMap, Google, Microsoft) ·
      Forecast: Copernicus GloFAS via Open-Meteo · Team AlphaMatrix · Open source (Apache-2.0)
    </footer>
  );
}
