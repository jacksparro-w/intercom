import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ModalDialog } from "@/components/ui/ModalDialog";
import { LeftSidebar } from "@/components/workspace/LeftSidebar";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";

vi.mock("next/navigation", () => ({
  useRouter: () => ({
    push: vi.fn(),
    replace: vi.fn(),
  }),
}));

describe("Phase 1 — Foundation UI & RBAC Navigation", () => {
  it("hides Admin navigation item for regular employees and displays it for Super Admin", () => {
    useWorkspaceStore.setState({
      user: {
        id: "u-emp",
        email: "rohan.kapoor@sagittariuz.com",
        status: "active",
        email_verified: true,
        mfa_enabled: false,
        onboarding_completed: true,
        dnd_enabled: false,
        dnd_until: null,
        roles: ["employee"],
        permissions: ["messages:send"],
        csrf_token: "csrf-1",
        profile: {
          id: "p-1",
          user_id: "u-emp",
          email: "rohan.kapoor@sagittariuz.com",
          user_status: "active",
          employee_code: "SGZ-005",
          full_name: "Rohan Kapoor",
          department_id: null,
          department_name: "Engineering",
          team_id: null,
          team_name: null,
          manager_id: null,
          manager_name: null,
          designation: "Senior Engineer",
          contact_number: null,
          avatar_url: null,
          bio: null,
          status_text: null,
          availability_status: "available",
          is_online: true,
          joining_date: null,
          location_office: "Bengaluru HQ",
          roles: ["employee"],
        },
        privacy_settings: {},
        notification_preferences: {},
      },
      activeModule: "chats",
    });

    const { rerender } = render(<LeftSidebar unreadNotificationsCount={3} />);
    expect(screen.queryByText("Admin")).not.toBeInTheDocument();
    expect(screen.getAllByText("Chats").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Pocket").length).toBeGreaterThan(0);

    // Elevate to super_admin -> Admin item appears
    useWorkspaceStore.setState((prev) => ({
      user: prev.user ? { ...prev.user, roles: ["super_admin"] } : null,
    }));
    rerender(<LeftSidebar unreadNotificationsCount={3} />);
    expect(screen.getByText("Admin")).toBeInTheDocument();
  });

  it("switches workspace modules when navigation items are clicked", () => {
    render(<LeftSidebar />);
    const groupsBtn = document.getElementById("nav-groups");
    expect(groupsBtn).not.toBeNull();
    fireEvent.click(groupsBtn!);
    expect(useWorkspaceStore.getState().activeModule).toBe("groups");
  });

  it("opens native <dialog> modal with accessible h1 heading and closes cleanly", () => {
    const onClose = vi.fn();
    render(
      <ModalDialog
        open={true}
        onClose={onClose}
        title="Invite Sagittariuz Employee"
        description="Restricted to company email domains"
      >
        <p>Invitation form body</p>
      </ModalDialog>
    );

    const heading = screen.getByRole("heading", {
      level: 1,
      name: "Invite Sagittariuz Employee",
    });
    expect(heading).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText("Close dialog"));
    expect(onClose).toHaveBeenCalled();
  });
});
