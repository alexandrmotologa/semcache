"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Layers, SlidersHorizontal, AlignLeft } from "lucide-react";

const NAV_ITEMS = [
  { href: "/", label: "Comparator", icon: Layers },
  { href: "/sweep", label: "Threshold Sweep", icon: SlidersHorizontal },
  { href: "/prefix", label: "Prefix Auditor", icon: AlignLeft },
];

export function NavBar() {
  const pathname = usePathname();

  return (
    <header className="sticky top-0 z-40 border-b border-[#30363D] bg-[#0D1117]/95 backdrop-blur">
      <div className="mx-auto flex w-full max-w-[1440px] flex-col gap-2 px-4 py-2 sm:h-14 sm:flex-row sm:items-center sm:justify-between sm:gap-3 sm:px-6 sm:py-0 lg:px-8">
        <Link
          href="/"
          className="btn-nowrap flex items-center gap-2.5 self-start text-[#E6EDF3] hover:text-white sm:self-auto"
        >
          <span
            aria-hidden="true"
            className="flex h-7 w-7 items-center justify-center rounded border border-[#30363D] bg-[#161B22]"
          >
            <svg width="16" height="16" viewBox="0 0 16 16" fill="none">
              <rect x="2" y="2" width="12" height="2.4" rx="1" fill="#38BDF8" />
              <rect x="2" y="6.8" width="9" height="2.4" rx="1" fill="#22C55E" />
              <rect x="2" y="11.6" width="6" height="2.4" rx="1" fill="#E3B341" />
            </svg>
          </span>
          <span className="font-display text-base font-bold tracking-tight">
            semcache
          </span>
        </Link>

        <nav
          aria-label="Primary"
          className="flex flex-wrap items-center gap-1"
        >
          {NAV_ITEMS.map(({ href, label, icon: Icon }) => {
            const active = pathname === href;
            return (
              <Link
                key={href}
                href={href}
                aria-current={active ? "page" : undefined}
                className={`btn-nowrap inline-flex items-center gap-1.5 rounded-md border px-2 py-1 text-xs font-medium transition-colors sm:px-3 sm:py-1.5 sm:text-sm ${
                  active
                    ? "border-[#38BDF8]/60 bg-[#1F2937] text-[#E6EDF3]"
                    : "border-transparent text-[#9BA3AF] hover:bg-[#161B22] hover:text-[#E6EDF3]"
                }`}
              >
                <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span>{label}</span>
              </Link>
            );
          })}
        </nav>
      </div>
    </header>
  );
}
