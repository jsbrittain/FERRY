"use client";

import Link from "next/link";
import { useEffect, useMemo } from "react";
import { usePathname, useRouter } from "next/navigation";
import { useAuth } from "@/lib/AuthContext";

interface AdminTab {
  href: string;
  label: string;
  requiredCapability: string;
}

const adminTabs: AdminTab[] = [
  { href: "/admin", label: "Data Resources", requiredCapability: "data.manage" },
  { href: "/admin/environments", label: "Environments", requiredCapability: "environment.manage" },
  { href: "/admin/executions", label: "Executions", requiredCapability: "execution.read" },
  { href: "/admin/terms", label: "Terms", requiredCapability: "terms.manage" },
  { href: "/admin/audit", label: "Audit Log", requiredCapability: "audit.read" },
  { href: "/admin/users", label: "Users", requiredCapability: "user.manage" },
  { href: "/admin/settings", label: "Settings", requiredCapability: "settings.manage" },
];

export default function AdminLayout({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { user } = useAuth();

  // Stable identity: a fresh array on every render re-fires the effect below.
  const visibleTabs = useMemo(
    () =>
      user !== null
        ? adminTabs.filter((tab) =>
            user.capabilities.includes(tab.requiredCapability),
          )
        : [],
    [user],
  );

  // `/admin` is itself the default tab, so replacing it with itself is a no-op
  // that Next 16 treats as a live transition — which swallows the next click.
  useEffect(() => {
    const first = visibleTabs[0];
    if (pathname === "/admin" && first && first.href !== pathname) {
      router.replace(first.href);
    }
  }, [pathname, visibleTabs, router]);

  const baseStyle: React.CSSProperties = {
    display: "flex",
    gap: "var(--spacing-md)",
    marginBottom: "var(--spacing-lg)",
    borderBottom: "1px solid var(--color-border)",
    paddingBottom: "var(--spacing-sm)",
  };

  return (
    <div>
      <h1 className="page-title">Admin</h1>

      {visibleTabs.length > 0 && (
        <nav style={baseStyle} aria-label="Admin tabs">
          {visibleTabs.map((tab) => {
            const isActive = pathname === tab.href;
            return (
              <Link
                key={tab.href}
                href={tab.href}
                style={{
                  color: isActive ? "var(--color-primary)" : "var(--color-text-secondary)",
                  fontWeight: isActive ? 600 : 500,
                  fontSize: "0.9rem",
                  textDecoration: "none",
                  paddingBottom: "var(--spacing-sm)",
                  borderBottom: isActive ? "2px solid var(--color-primary)" : "2px solid transparent",
                }}
              >
                {tab.label}
              </Link>
            );
          })}
        </nav>
      )}

      {children}
    </div>
  );
}
