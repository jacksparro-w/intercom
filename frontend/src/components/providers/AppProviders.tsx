"use client";

import React, { useEffect, useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { apiFetch } from "@/lib/api";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";
import type { AuthUser, ColorSchemePreference } from "@/types/models";

export function AppProviders({ children }: { children: React.ReactNode }) {
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            staleTime: 15_000,
            retry: 1,
            refetchOnWindowFocus: false,
          },
        },
      })
  );

  const setUser = useWorkspaceStore((s) => s.setUser);
  const setAuthChecked = useWorkspaceStore((s) => s.setAuthChecked);
  const setColorScheme = useWorkspaceStore((s) => s.setColorScheme);

  useEffect(() => {
    try {
      const stored = localStorage.getItem("color-scheme");
      if (stored === "light" || stored === "dark") {
        setColorScheme(stored as ColorSchemePreference);
      }
    } catch {
      // Ignore restricted storage
    }

    const onStorage = (e: StorageEvent) => {
      if (e.key === "color-scheme") {
        const val = e.newValue;
        setColorScheme(
          val === "light" || val === "dark" ? val : "system"
        );
      }
    };
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, [setColorScheme]);

  useEffect(() => {
    let active = true;
    apiFetch<AuthUser>("/api/auth/me")
      .then((me) => {
        if (active) {
          setUser(me);
          setAuthChecked(true);
        }
      })
      .catch(() => {
        if (active) {
          setUser(null);
          setAuthChecked(true);
        }
      });
    return () => {
      active = false;
    };
  }, [setAuthChecked, setUser]);

  return (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  );
}
