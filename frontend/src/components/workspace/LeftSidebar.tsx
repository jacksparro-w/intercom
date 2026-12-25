"use client";

import React from "react";
import { useRouter } from "next/navigation";
import {
  Bell,
  Bookmark,
  Building2,
  CircleDot,
  FolderOpen,
  Hash,
  LogOut,
  MessageSquare,
  PanelLeftClose,
  PanelLeftOpen,
  Phone,
  Search,
  Settings,
  ShieldAlert,
  Users,
  Video,
} from "lucide-react";
import { SagittariuzLogo } from "@/components/brand/SagittariuzLogo";
import { UserAvatar } from "@/components/ui/Primitives";
import { apiFetch } from "@/lib/api";
import { cn } from "@/lib/utils";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";
import type { WorkspaceModule } from "@/types/models";

interface NavItem {
  id: WorkspaceModule;
  label: string;
  icon: React.ReactNode;
  adminOnly?: boolean;
}

const NAV_ITEMS: NavItem[] = [
  { id: "chats", label: "Chats", icon: <MessageSquare className="h-4 w-4" /> },
  { id: "groups", label: "Groups", icon: <Users className="h-4 w-4" /> },
  { id: "channels", label: "Channels", icon: <Hash className="h-4 w-4" /> },
  { id: "stories", label: "Stories", icon: <CircleDot className="h-4 w-4" /> },
  { id: "calls", label: "Calls", icon: <Phone className="h-4 w-4" /> },
  { id: "meetings", label: "Meetings", icon: <Video className="h-4 w-4" /> },
  { id: "files", label: "Files", icon: <FolderOpen className="h-4 w-4" /> },
  { id: "pocket", label: "Pocket", icon: <Bookmark className="h-4 w-4" /> },
  { id: "directory", label: "Directory", icon: <Building2 className="h-4 w-4" /> },
  { id: "settings", label: "Settings", icon: <Settings className="h-4 w-4" /> },
  {
    id: "admin",
    label: "Admin",
    icon: <ShieldAlert className="h-4 w-4" />,
    adminOnly: true,
  },
];

export function LeftSidebar({
  unreadNotificationsCount = 0,
}: {
  unreadNotificationsCount?: number;
}) {
  const router = useRouter();
  const user = useWorkspaceStore((s) => s.user);
  const activeModule = useWorkspaceStore((s) => s.activeModule);
  const sidebarCollapsed = useWorkspaceStore((s) => s.sidebarCollapsed);
  const wsConnected = useWorkspaceStore((s) => s.wsConnected);
  const setActiveModule = useWorkspaceStore((s) => s.setActiveModule);
  const toggleSidebar = useWorkspaceStore((s) => s.toggleSidebar);
  const setGlobalSearchOpen = useWorkspaceStore((s) => s.setGlobalSearchOpen);
  const setNotificationsDrawerOpen = useWorkspaceStore(
    (s) => s.setNotificationsDrawerOpen
  );
  const setUser = useWorkspaceStore((s) => s.setUser);

  const hasAdminAccess = Boolean(
    user?.roles.some((r) =>
      ["super_admin", "hr_admin", "department_admin"].includes(r)
    )
  );

  const handleLogout = async () => {
    try {
      await apiFetch("/api/auth/logout", { method: "POST" });
    } catch {
      // Clear local session regardless
    }
    setUser(null);
    router.push("/login");
  };

  const visibleItems = NAV_ITEMS.filter(
    (item) => !item.adminOnly || hasAdminAccess
  );

  return (
    <>
      {/* Desktop & Tablet Left Rail (#111827 navy sidebar) */}
      <aside
        aria-label="Primary workspace navigation"
        className={cn(
          "hidden md:flex md:flex-col md:justify-between border-r border-slate-800 bg-sidebar text-slate-200 transition-all duration-200 shrink-0",
          sidebarCollapsed ? "w-[72px]" : "w-60"
        )}
      >
        <div className="flex flex-col gap-3 p-3">
          <div className="flex items-center justify-between px-1 py-1">
            <SagittariuzLogo collapsed={sidebarCollapsed} lightText />
            <button
              type="button"
              id="sidebar-collapse-toggle"
              onClick={toggleSidebar}
              aria-label={
                sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar"
              }
              className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white"
            >
              {sidebarCollapsed ? (
                <PanelLeftOpen className="h-4 w-4" />
              ) : (
                <PanelLeftClose className="h-4 w-4" />
              )}
            </button>
          </div>

          <div className="flex items-center gap-1.5">
            <button
              type="button"
              id="open-global-search-btn"
              onClick={() => setGlobalSearchOpen(true)}
              aria-label="Global search"
              className={cn(
                "flex flex-1 items-center gap-2 rounded-lg border border-slate-800 bg-slate-900/70 px-2.5 py-2 text-xs text-slate-400 transition hover:border-slate-700 hover:text-white",
                sidebarCollapsed && "justify-center px-0"
              )}
            >
              <Search className="h-3.5 w-3.5 shrink-0" />
              {!sidebarCollapsed ? (
                <span className="truncate">Search workspace...</span>
              ) : null}
            </button>

            <button
              type="button"
              id="open-notifications-btn"
              onClick={() => setNotificationsDrawerOpen(true)}
              aria-label="Notifications"
              className="relative flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-slate-800 bg-slate-900/70 text-slate-300 hover:border-slate-700 hover:text-white"
            >
              <Bell className="h-3.5 w-3.5" />
              {unreadNotificationsCount > 0 ? (
                <span className="absolute -top-1 -right-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-brand px-1 text-[10px] font-bold text-white">
                  {unreadNotificationsCount > 99
                    ? "99+"
                    : unreadNotificationsCount}
                </span>
              ) : null}
            </button>
          </div>

          <nav className="mt-1 flex flex-col gap-0.5">
            {visibleItems.map((item) => {
              const active = activeModule === item.id;
              return (
                <button
                  key={item.id}
                  id={`nav-${item.id}`}
                  type="button"
                  onClick={() => setActiveModule(item.id)}
                  aria-current={active ? "page" : undefined}
                  title={sidebarCollapsed ? item.label : undefined}
                  className={cn(
                    "flex items-center gap-3 rounded-lg px-3 py-2 text-xs font-medium transition",
                    active
                      ? "bg-brand text-white shadow-xs"
                      : "text-slate-300 hover:bg-slate-800/80 hover:text-white",
                    sidebarCollapsed && "justify-center px-0"
                  )}
                >
                  {item.icon}
                  {!sidebarCollapsed ? <span>{item.label}</span> : null}
                </button>
              );
            })}
          </nav>
        </div>

        {/* User Profile Footer */}
        <div className="border-t border-slate-800 p-3">
          <div
            className={cn(
              "flex items-center gap-2.5",
              sidebarCollapsed && "flex-col"
            )}
          >
            <button
              type="button"
              onClick={() => setActiveModule("settings")}
              className="flex min-w-0 flex-1 items-center gap-2.5 rounded-lg p-1 text-left hover:bg-slate-800/70"
            >
              <UserAvatar
                name={user?.profile?.full_name ?? user?.email ?? "Employee"}
                avatarUrl={user?.profile?.avatar_url}
                isOnline={wsConnected}
                size="sm"
              />
              {!sidebarCollapsed ? (
                <div className="min-w-0 flex-1">
                  <div className="truncate text-xs font-semibold text-slate-100">
                    {user?.profile?.full_name ?? user?.email}
                  </div>
                  <div className="truncate text-[11px] text-slate-400">
                    {user?.profile?.designation ?? "Sagittariuz"}
                  </div>
                </div>
              ) : null}
            </button>
            <button
              type="button"
              id="logout-button"
              onClick={handleLogout}
              aria-label="Sign out"
              title="Sign out"
              className="rounded-lg p-2 text-slate-400 hover:bg-slate-800 hover:text-rose-400"
            >
              <LogOut className="h-4 w-4" />
            </button>
          </div>
        </div>
      </aside>

      {/* Mobile Simplified Bottom Navigation */}
      <nav
        aria-label="Mobile workspace navigation"
        className="fixed inset-x-0 bottom-0 z-30 flex items-center justify-around border-t border-slate-800 bg-sidebar px-1 py-1.5 text-slate-300 md:hidden"
      >
        {visibleItems.slice(0, 6).map((item) => {
          const active = activeModule === item.id;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => setActiveModule(item.id)}
              className={cn(
                "flex flex-col items-center gap-0.5 rounded-lg px-2 py-1 text-[10px] font-medium",
                active ? "text-brand" : "text-slate-400"
              )}
            >
              {item.icon}
              <span>{item.label}</span>
            </button>
          );
        })}
        <button
          type="button"
          onClick={() => setActiveModule("settings")}
          className={cn(
            "flex flex-col items-center gap-0.5 rounded-lg px-2 py-1 text-[10px] font-medium",
            activeModule === "settings" ? "text-brand" : "text-slate-400"
          )}
        >
          <Settings className="h-4 w-4" />
          <span>More</span>
        </button>
      </nav>
    </>
  );
}
