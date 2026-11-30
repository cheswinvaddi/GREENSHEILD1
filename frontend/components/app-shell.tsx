"use client";

import {
  Activity,
  BarChart3,
  Compass,
  Layers3,
  Leaf,
  Map,
  Menu,
  Shield,
  SlidersHorizontal,
  Sparkles,
  X,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { useCallback, useState } from "react";
import { api } from "@/lib/api";
import { useRemote } from "@/hooks/use-remote";

const navigation = [
  { label: "Overview", href: "/", icon: BarChart3 },
  { label: "Heat map", href: "/heat-map", icon: Map },
  { label: "Land cover", href: "/land-cover", icon: Layers3 },
  { label: "Susceptibility", href: "/susceptibility", icon: Activity },
  { label: "Recommendations", href: "/recommendations", icon: Leaf },
  { label: "Scenario simulation", href: "/simulation", icon: SlidersHorizontal },
  { label: "About the project", href: "/about", icon: Compass },
];

function ApiStatus() {
  const loadHealth = useCallback((signal: AbortSignal) => api.health(signal), []);
  const { data, error, loading } = useRemote(loadHealth);

  if (loading) {
    return <span className="status-pill status-neutral">Connecting to API</span>;
  }
  if (error || !data) {
    return <span className="status-pill status-error">API unavailable</span>;
  }
  return <span className="status-pill status-online">Project API online</span>;
}

function Sidebar({
  onNavigate,
  pathname,
}: {
  onNavigate?: () => void;
  pathname: string;
}) {
  return (
    <div className="flex h-full flex-col">
      <Link
        className="flex items-center gap-3 px-5 py-6"
        href="/"
        onClick={onNavigate}
      >
        <span className="grid h-11 w-11 place-items-center rounded-2xl bg-emerald-800 text-white shadow-sm">
          <Shield aria-hidden className="h-6 w-6" />
        </span>
        <span>
          <span className="block text-base font-bold tracking-[0.08em] text-slate-950">
            GREEN SHIELD
          </span>
          <span className="mt-0.5 block text-[10px] font-semibold uppercase tracking-[0.13em] text-slate-500">
            Urban climate intelligence
          </span>
        </span>
      </Link>

      <div className="px-5 pb-2 pt-5 text-[10px] font-bold uppercase tracking-[0.18em] text-slate-400">
        Workspace
      </div>
      <nav aria-label="Main navigation" className="space-y-1 px-3">
        {navigation.map(({ label, href, icon: Icon }) => {
          const active = pathname === href;
          return (
            <Link
              aria-current={active ? "page" : undefined}
              className={`group flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium transition-colors ${
                active
                  ? "bg-emerald-50 text-emerald-900 ring-1 ring-emerald-100"
                  : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
              }`}
              href={href}
              key={href}
              onClick={onNavigate}
            >
              <Icon
                aria-hidden
                className={`h-[18px] w-[18px] ${
                  active ? "text-emerald-800" : "text-slate-400 group-hover:text-slate-600"
                }`}
              />
              {label}
            </Link>
          );
        })}
      </nav>

      <div className="mt-auto p-4">
        <div className="rounded-2xl border border-emerald-100 bg-gradient-to-br from-emerald-50 to-sky-50 p-4">
          <div className="flex items-center gap-2 text-emerald-900">
            <Sparkles aria-hidden className="h-4 w-4" />
            <p className="text-xs font-semibold">Evidence-led analysis</p>
          </div>
          <p className="mt-2 text-xs leading-5 text-slate-600">
            Explore satellite-derived surface patterns and transparent screening outputs.
          </p>
        </div>
      </div>
    </div>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const [mobileOpen, setMobileOpen] = useState(false);
  const activePage =
    navigation.find((item) => item.href === pathname)?.label ?? "GREEN SHIELD";

  return (
    <div className="min-h-screen bg-[#f5f8f6] text-slate-900">
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-[258px] border-r border-slate-200 bg-white md:block">
        <Sidebar pathname={pathname} />
      </aside>

      {mobileOpen ? (
        <div className="fixed inset-0 z-50 md:hidden">
          <button
            aria-label="Close navigation"
            className="absolute inset-0 bg-slate-950/30"
            onClick={() => setMobileOpen(false)}
            type="button"
          />
          <aside className="absolute inset-y-0 left-0 w-[min(84vw,300px)] bg-white shadow-2xl">
            <div className="absolute right-3 top-4">
              <button
                aria-label="Close menu"
                className="rounded-lg p-2 text-slate-600 hover:bg-slate-100"
                onClick={() => setMobileOpen(false)}
                type="button"
              >
                <X aria-hidden className="h-5 w-5" />
              </button>
            </div>
            <Sidebar onNavigate={() => setMobileOpen(false)} pathname={pathname} />
          </aside>
        </div>
      ) : null}

      <div className="min-h-screen md:pl-[258px]">
        <header className="sticky top-0 z-20 flex h-[68px] items-center justify-between border-b border-slate-200/80 bg-white/95 px-4 backdrop-blur sm:px-7">
          <div className="flex items-center gap-3">
            <button
              aria-label="Open navigation"
              className="rounded-lg p-2 text-slate-600 hover:bg-slate-100 md:hidden"
              onClick={() => setMobileOpen(true)}
              type="button"
            >
              <Menu aria-hidden className="h-5 w-5" />
            </button>
            <div>
              <p className="text-sm font-semibold text-slate-800">{activePage}</p>
              <p className="hidden text-[11px] text-slate-500 sm:block">
                Hyderabad, Telangana · 2025 satellite assessment
              </p>
            </div>
          </div>
          <ApiStatus />
        </header>
        <main className="mx-auto w-full max-w-[1600px] px-4 py-6 sm:px-7 sm:py-8 lg:px-9">
          {children}
          <footer className="mt-10 border-t border-slate-200 pt-5 text-xs leading-5 text-slate-500">
            GREEN SHIELD · Geospatial screening for urban surface heat. Satellite land
            surface temperature is not atmospheric air temperature.
          </footer>
        </main>
      </div>
    </div>
  );
}
