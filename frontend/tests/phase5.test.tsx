import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AdminDashboardModule } from "@/components/admin/AdminDashboardModule";
import { GlobalSearchModal } from "@/components/workspace/GlobalSearchModal";
import { NotificationsModal } from "@/components/workspace/NotificationsModal";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";

const apiFetchMock = vi.fn().mockImplementation((url: string) => {
  if (url === "/api/admin/overview") {
    return Promise.resolve({
      total_employees: 7,
      active_employees: 6,
      pending_approvals: 0,
      online_employees: 4,
      total_messages: 42,
      active_groups: 3,
      active_channels: 8,
      meetings_scheduled: 2,
      storage_consumption_bytes: 2097152,
      open_moderation_reports: 1,
    });
  }
  if (url === "/api/departments") {
    return Promise.resolve([
      {
        id: "dept-eng",
        name: "Engineering",
        code: "ENG",
        description: "Core Platform",
        manager_id: null,
        teams: [],
      },
    ]);
  }
  if (url === "/api/departments/roles") {
    return Promise.resolve([]);
  }
  if (url === "/api/channels") {
    return Promise.resolve([]);
  }
  if (url.startsWith("/api/search?")) {
    return Promise.resolve({
      query: "Platform",
      employees: [
        {
          user_id: "u-1",
          full_name: "Vikram Rao",
          employee_code: "SGZ-003",
          designation: "VP Engineering",
          department_name: "Engineering",
          email: "vikram.rao@sagittariuz.com",
        },
      ],
      direct_messages: [],
      group_messages: [],
      channels: [
        {
          id: "ch-eng",
          conversation_id: "conv-eng",
          name: "Engineering",
          slug: "engineering",
          category: "engineering",
        },
      ],
      files: [],
      announcements: [],
      meetings: [],
    });
  }
  return Promise.resolve({ status: "ok" });
});

vi.mock("@/lib/api", () => ({
  API_BASE_URL: "http://localhost:8000",
  apiFetch: (...args: unknown[]) => apiFetchMock(...args),
  ApiError: class extends Error {
    detail = "error";
  },
}));

describe("Phase 5 — Global Search, Notifications & Admin Dashboard UI", () => {
  it("renders GlobalSearchModal results across employees and channels", async () => {
    useWorkspaceStore.setState({ globalSearchOpen: true });
    const qc = new QueryClient();
    render(
      <QueryClientProvider client={qc}>
        <GlobalSearchModal />
      </QueryClientProvider>
    );

    const input = screen.getByPlaceholderText(
      "Search anything in Sagittariuz Connect..."
    );
    fireEvent.change(input, { target: { value: "Platform" } });

    expect(
      await screen.findByText("Vikram Rao (SGZ-003)")
    ).toBeInTheDocument();
    expect(screen.getByText("#engineering")).toBeInTheDocument();
    useWorkspaceStore.setState({ globalSearchOpen: false });
  });

  it("renders NotificationsModal unread badge and Mark All as Read button", async () => {
    useWorkspaceStore.setState({ notificationsDrawerOpen: true });
    const qc = new QueryClient();
    render(
      <QueryClientProvider client={qc}>
        <NotificationsModal
          unreadCount={1}
          notifications={[
            {
              id: "notif-1",
              type: "announcement",
              title: "New Company Announcement",
              body: "Q1 Town Hall scheduled for Friday",
              action_url: null,
              payload: { conversation_id: "conv-ann" },
              read_at: null,
              created_at: new Date().toISOString(),
            },
          ]}
        />
      </QueryClientProvider>
    );

    expect(
      screen.getByText("New Company Announcement")
    ).toBeInTheDocument();
    const markAllBtn = screen.getByText("Mark All as Read");
    fireEvent.click(markAllBtn);
    expect(apiFetchMock).toHaveBeenCalledWith("/api/notifications/read-all", {
      method: "POST",
    });
    useWorkspaceStore.setState({ notificationsDrawerOpen: false });
  });

  it("renders AdminDashboardModule metrics and governance tabs for Super Admin", async () => {
    useWorkspaceStore.setState({
      user: {
        id: "u-admin",
        email: "arjun.mehta@sagittariuz.com",
        status: "active",
        email_verified: true,
        mfa_enabled: false,
        onboarding_completed: true,
        dnd_enabled: false,
        dnd_until: null,
        roles: ["super_admin"],
        permissions: ["platform:manage", "audit:read", "security:manage"],
        csrf_token: "csrf-123",
        profile: null,
        notification_preferences: {},
        privacy_settings: {},
      },
    });
    const qc = new QueryClient();
    render(
      <QueryClientProvider client={qc}>
        <AdminDashboardModule />
      </QueryClientProvider>
    );

    expect(
      await screen.findByText("Sagittariuz Administrative Console")
    ).toBeInTheDocument();
    expect(await screen.findByText("42")).toBeInTheDocument();
    expect(screen.getByText("Security, Audit & Retention")).toBeInTheDocument();
  });
});
