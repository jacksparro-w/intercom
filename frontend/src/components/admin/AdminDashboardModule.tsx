"use client";

import React, { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  Building2,
  Download,
  FileWarning,
  HardDrive,
  Megaphone,
  MessageSquare,
  ShieldCheck,
  UserPlus,
  Users,
  Video,
} from "lucide-react";
import { Badge, Button, Input } from "@/components/ui/Primitives";
import { API_BASE_URL, ApiError, apiFetch } from "@/lib/api";
import { formatBytes, formatRelativeTime } from "@/lib/utils";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";
import type {
  ChannelItem,
  Department,
  EmployeeProfile,
  RoleDefinition,
} from "@/types/models";

interface AdminOverviewData {
  total_employees: number;
  active_employees: number;
  pending_approvals: number;
  online_employees: number;
  total_messages: number;
  active_groups: number;
  active_channels: number;
  meetings_scheduled: number;
  storage_consumption_bytes: number;
  open_moderation_reports: number;
}

interface ModerationReport {
  id: string;
  message_id: string;
  reported_content: string;
  sender_name: string;
  reporter_name: string;
  reason: string;
  status: string;
  created_at: string;
}

interface AuditLogRow {
  id: string;
  actor_name: string;
  action: string;
  target_type: string;
  target_id: string | null;
  severity: string;
  ip_address: string | null;
  created_at: string;
}

interface RetentionRow {
  scope: string;
  retention_days: number;
  allow_user_clear_history: boolean;
  legal_hold_enabled: boolean;
}

export function AdminDashboardModule() {
  const queryClient = useQueryClient();
  const user = useWorkspaceStore((s) => s.user);
  const isSuperAdmin = Boolean(user?.roles.includes("super_admin"));

  const [tab, setTab] = useState<
    "overview" | "employees" | "organization" | "moderation" | "security"
  >("overview");
  const [banner, setBanner] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Invite form
  const [invEmail, setInvEmail] = useState("");
  const [invCode, setInvCode] = useState("");
  const [invName, setInvName] = useState("");
  const [invDesignation, setInvDesignation] = useState("Software Engineer");
  const [invRole, setInvRole] = useState("employee");
  const [generatedInviteUrl, setGeneratedInviteUrl] = useState<string | null>(
    null
  );

  // Department & Team form
  const [deptName, setDeptName] = useState("");
  const [deptCode, setDeptCode] = useState("");
  const [teamName, setTeamName] = useState("");
  const [teamDeptId, setTeamDeptId] = useState("");

  // Announcement publisher
  const [annChannelConvId, setAnnChannelConvId] = useState("");
  const [annContent, setAnnContent] = useState("");

  const overviewQuery = useQuery({
    queryKey: ["admin-overview"],
    queryFn: () => apiFetch<AdminOverviewData>("/api/admin/overview"),
  });

  const employeesQuery = useQuery({
    queryKey: ["admin-employees"],
    queryFn: () =>
      apiFetch<{ items: EmployeeProfile[] }>(
        "/api/employees?include_inactive=true&limit=150"
      ),
    enabled: tab === "employees",
  });

  const deptsQuery = useQuery({
    queryKey: ["departments"],
    queryFn: () => apiFetch<Department[]>("/api/departments"),
  });

  const rolesQuery = useQuery({
    queryKey: ["roles"],
    queryFn: () => apiFetch<RoleDefinition[]>("/api/departments/roles"),
    enabled: tab === "organization" || tab === "employees",
  });

  const channelsQuery = useQuery({
    queryKey: ["channels-admin"],
    queryFn: () => apiFetch<ChannelItem[]>("/api/channels"),
    enabled: tab === "moderation",
  });

  const reportsQuery = useQuery({
    queryKey: ["admin-reports"],
    queryFn: () => apiFetch<ModerationReport[]>("/api/admin/reports"),
    enabled: tab === "moderation",
  });

  const auditQuery = useQuery({
    queryKey: ["admin-audit"],
    queryFn: () => apiFetch<AuditLogRow[]>("/api/admin/audit-logs?limit=80"),
    enabled: tab === "security" && isSuperAdmin,
  });

  const retentionQuery = useQuery({
    queryKey: ["admin-retention"],
    queryFn: () => apiFetch<RetentionRow[]>("/api/admin/retention"),
    enabled: tab === "security" && isSuperAdmin,
  });

  const handleCreateInvitation = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      const res = await apiFetch<{ invite_url: string }>(
        "/api/auth/invitations",
        {
          method: "POST",
          body: JSON.stringify({
            email: invEmail,
            employee_code: invCode,
            full_name: invName || null,
            designation: invDesignation,
            role_slug: invRole,
          }),
        }
      );
      setGeneratedInviteUrl(res.invite_url);
      setInvEmail("");
      setInvCode("");
      setInvName("");
      setBanner("Employee invitation created.");
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Invitation failed.");
    }
  };

  const handleEmployeeStatusOrRole = async (
    userId: string,
    body: Record<string, unknown>
  ) => {
    setError(null);
    try {
      await apiFetch(`/api/employees/${userId}`, {
        method: "PATCH",
        body: JSON.stringify(body),
      });
      await queryClient.invalidateQueries({ queryKey: ["admin-employees"] });
      await queryClient.invalidateQueries({ queryKey: ["admin-overview"] });
      setBanner("Employee record updated.");
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Update failed.");
    }
  };

  const handleApproveEmployee = async (userId: string) => {
    await apiFetch(`/api/employees/${userId}/approve?role_slug=employee`, {
      method: "POST",
    });
    await queryClient.invalidateQueries({ queryKey: ["admin-employees"] });
    await queryClient.invalidateQueries({ queryKey: ["admin-overview"] });
    setBanner("Employee approved and granted workspace access.");
  };

  const handleCreateDept = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await apiFetch("/api/departments", {
        method: "POST",
        body: JSON.stringify({ name: deptName, code: deptCode }),
      });
      setDeptName("");
      setDeptCode("");
      await queryClient.invalidateQueries({ queryKey: ["departments"] });
      setBanner("Department created.");
    } catch (err) {
      setError(
        err instanceof ApiError ? err.detail : "Failed to create department."
      );
    }
  };

  const handleCreateTeam = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!teamDeptId) return;
    try {
      await apiFetch("/api/departments/teams", {
        method: "POST",
        body: JSON.stringify({ department_id: teamDeptId, name: teamName }),
      });
      setTeamName("");
      setBanner("Team created.");
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to create team.");
    }
  };

  const handlePublishAnnouncement = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!annChannelConvId || !annContent.trim()) return;
    try {
      await apiFetch("/api/messages", {
        method: "POST",
        body: JSON.stringify({
          conversation_id: annChannelConvId,
          content: annContent,
          message_type: "announcement",
          is_announcement: true,
        }),
      });
      setAnnContent("");
      setBanner("Official announcement published and broadcasted.");
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.detail
          : "Not authorized to publish in selected channel."
      );
    }
  };

  const handleModerate = async (
    reportId: string,
    status: "actioned" | "dismissed",
    deleteMessage: boolean
  ) => {
    await apiFetch(`/api/admin/reports/${reportId}`, {
      method: "PATCH",
      body: JSON.stringify({
        status,
        delete_message: deleteMessage,
      }),
    });
    await queryClient.invalidateQueries({ queryKey: ["admin-reports"] });
    await queryClient.invalidateQueries({ queryKey: ["admin-overview"] });
  };

  const updateRetention = async (row: RetentionRow) => {
    await apiFetch(`/api/admin/retention/${row.scope}`, {
      method: "PUT",
      body: JSON.stringify({
        retention_days: row.retention_days,
        allow_user_clear_history: row.allow_user_clear_history,
        legal_hold_enabled: row.legal_hold_enabled,
      }),
    });
    await queryClient.invalidateQueries({ queryKey: ["admin-retention"] });
    setBanner(`Updated retention policy for ${row.scope}.`);
  };

  const kpi = overviewQuery.data;

  return (
    <div className="flex-1 overflow-y-auto bg-canvas p-6 pb-20 md:pb-8">
      <div className="mx-auto max-w-6xl space-y-6">
        <header className="flex flex-wrap items-center justify-between gap-4 border-b border-line pb-4">
          <div>
            <h1 className="text-lg font-semibold text-ink">
              Sagittariuz Administrative Console
            </h1>
            <p className="text-xs text-muted">
              Enterprise governance, employee lifecycle, content moderation, retention policies, and audit compliance.
            </p>
          </div>
          {isSuperAdmin ? (
            <div className="flex gap-2">
              <a
                href={`${API_BASE_URL}/api/admin/reports/export.csv?kind=employees`}
                className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-line-strong bg-surface px-3 text-xs font-medium text-ink hover:bg-elevated"
              >
                <Download className="h-3.5 w-3.5" />
                <span>Employees CSV</span>
              </a>
              <a
                href={`${API_BASE_URL}/api/admin/reports/export.csv?kind=audit_logs`}
                className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-brand px-3 text-xs font-medium text-white hover:bg-brand-hover"
              >
                <Download className="h-3.5 w-3.5" />
                <span>Audit Log CSV</span>
              </a>
            </div>
          ) : null}
        </header>

        {banner ? (
          <div className="rounded-xl border border-success/30 bg-success/10 px-4 py-2.5 text-xs font-medium text-success">
            {banner}
          </div>
        ) : null}
        {error ? (
          <div className="rounded-xl border border-danger/30 bg-danger/10 px-4 py-2.5 text-xs font-medium text-danger">
            {error}
          </div>
        ) : null}

        {/* Sub-navigation tabs */}
        <div className="flex flex-wrap gap-1 rounded-xl border border-line bg-surface p-1">
          {(
            [
              ["overview", "Dashboard Overview"],
              ["employees", "Employee Management"],
              ["organization", "Departments & RBAC"],
              ["moderation", "Announcements & Moderation"],
              ...(isSuperAdmin
                ? ([["security", "Security, Audit & Retention"]] as const)
                : []),
            ] as const
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              onClick={() => setTab(id)}
              className={`rounded-lg px-3.5 py-2 text-xs font-medium transition ${
                tab === id
                  ? "bg-brand text-white"
                  : "text-muted hover:text-ink"
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        {/* 1. Overview KPIs */}
        {tab === "overview" && kpi ? (
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {[
              {
                label: "Total Employees",
                value: kpi.total_employees,
                sub: `${kpi.active_employees} active · ${kpi.pending_approvals} pending`,
                icon: Users,
              },
              {
                label: "Online Employees",
                value: kpi.online_employees,
                sub: "Live WebSocket sessions",
                icon: Activity,
              },
              {
                label: "Total Messages",
                value: kpi.total_messages,
                sub: `${kpi.active_groups} groups · ${kpi.active_channels} channels`,
                icon: MessageSquare,
              },
              {
                label: "Meetings Scheduled",
                value: kpi.meetings_scheduled,
                sub: "Upcoming & live sessions",
                icon: Video,
              },
              {
                label: "Active Groups",
                value: kpi.active_groups,
                sub: "Department & project squads",
                icon: Building2,
              },
              {
                label: "Active Channels",
                value: kpi.active_channels,
                sub: "Public, private & official",
                icon: Megaphone,
              },
              {
                label: "Storage Consumption",
                value: formatBytes(kpi.storage_consumption_bytes),
                sub: "Private S3 bucket media",
                icon: HardDrive,
              },
              {
                label: "Open Reports",
                value: kpi.open_moderation_reports,
                sub: "Flagged messages for review",
                icon: FileWarning,
              },
            ].map((card) => {
              const Icon = card.icon;
              return (
                <div
                  key={card.label}
                  className="rounded-xl border border-line bg-surface p-4"
                >
                  <div className="flex items-center justify-between text-xs text-muted">
                    <span>{card.label}</span>
                    <Icon className="h-4 w-4 text-brand" />
                  </div>
                  <div className="mt-2 text-2xl font-bold text-ink">
                    {card.value}
                  </div>
                  <div className="mt-1 text-[11px] text-muted">{card.sub}</div>
                </div>
              );
            })}
          </div>
        ) : null}

        {/* 2. Employee Management & Invitations */}
        {tab === "employees" ? (
          <div className="space-y-6">
            <section className="rounded-xl border border-line bg-surface p-5">
              <div className="mb-3 flex items-center gap-2">
                <UserPlus className="h-4 w-4 text-brand" />
                <h2 className="text-sm font-semibold text-ink">
                  Invite New Employee
                </h2>
              </div>
              <form
                onSubmit={handleCreateInvitation}
                className="grid gap-3 sm:grid-cols-5"
              >
                <Input
                  type="email"
                  required
                  placeholder="email@sagittariuz.com"
                  value={invEmail}
                  onChange={(e) => setInvEmail(e.target.value)}
                />
                <Input
                  required
                  placeholder="SGZ-201"
                  value={invCode}
                  onChange={(e) => setInvCode(e.target.value)}
                />
                <Input
                  placeholder="Full name"
                  value={invName}
                  onChange={(e) => setInvName(e.target.value)}
                />
                <select
                  value={invRole}
                  onChange={(e) => setInvRole(e.target.value)}
                  className="h-10 rounded-lg border border-line-strong bg-surface px-3 text-xs text-ink"
                >
                  <option value="employee">Employee</option>
                  <option value="team_leader">Team Leader</option>
                  <option value="department_admin">Department Admin</option>
                  <option value="hr_admin">HR Admin</option>
                  {isSuperAdmin ? (
                    <option value="super_admin">Super Admin</option>
                  ) : null}
                </select>
                <Button type="submit">Generate Invite</Button>
              </form>
              {generatedInviteUrl ? (
                <div className="mt-3 rounded-lg bg-elevated p-2.5 text-xs">
                  Onboarding Link:{" "}
                  <code className="font-mono text-brand select-all">
                    {generatedInviteUrl}
                  </code>
                </div>
              ) : null}
            </section>

            <section className="overflow-x-auto rounded-xl border border-line bg-surface">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-line bg-elevated/60 text-muted">
                  <tr>
                    <th className="px-4 py-3">Employee</th>
                    <th className="px-4 py-3">Department</th>
                    <th className="px-4 py-3">Role</th>
                    <th className="px-4 py-3">Status</th>
                    <th className="px-4 py-3">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {(employeesQuery.data?.items ?? []).map((emp) => (
                    <tr key={emp.user_id}>
                      <td className="px-4 py-3">
                        <div className="font-semibold text-ink">
                          {emp.full_name} ({emp.employee_code})
                        </div>
                        <div className="text-[11px] text-muted">
                          {emp.email} · {emp.designation}
                        </div>
                      </td>
                      <td className="px-4 py-3">
                        <select
                          value={emp.department_id ?? ""}
                          onChange={(e) =>
                            void handleEmployeeStatusOrRole(emp.user_id, {
                              department_id: e.target.value || null,
                            })
                          }
                          className="rounded border border-line-strong bg-surface px-2 py-1"
                        >
                          <option value="">Unassigned</option>
                          {(deptsQuery.data ?? []).map((d) => (
                            <option key={d.id} value={d.id}>
                              {d.name}
                            </option>
                          ))}
                        </select>
                      </td>
                      <td className="px-4 py-3">
                        {isSuperAdmin ? (
                          <select
                            value={emp.roles[0] ?? "employee"}
                            onChange={(e) =>
                              void handleEmployeeStatusOrRole(emp.user_id, {
                                role_slugs: [e.target.value],
                              })
                            }
                            className="rounded border border-line-strong bg-surface px-2 py-1"
                          >
                            {(rolesQuery.data ?? []).map((r) => (
                              <option key={r.slug} value={r.slug}>
                                {r.name}
                              </option>
                            ))}
                          </select>
                        ) : (
                          <Badge tone="brand">{emp.roles.join(", ")}</Badge>
                        )}
                      </td>
                      <td className="px-4 py-3">
                        <Badge
                          tone={
                            emp.user_status === "active"
                              ? "success"
                              : emp.user_status === "pending_approval"
                              ? "warning"
                              : "danger"
                          }
                        >
                          {emp.user_status}
                        </Badge>
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex gap-1.5">
                          {emp.user_status === "pending_approval" ? (
                            <Button
                              size="sm"
                              onClick={() =>
                                void handleApproveEmployee(emp.user_id)
                              }
                            >
                              Approve
                            </Button>
                          ) : null}
                          {emp.user_id !== user?.id && isSuperAdmin ? (
                            <Button
                              size="sm"
                              variant={
                                emp.user_status === "active"
                                  ? "danger"
                                  : "outline"
                              }
                              onClick={() =>
                                void handleEmployeeStatusOrRole(emp.user_id, {
                                  status:
                                    emp.user_status === "active"
                                      ? "deactivated"
                                      : "active",
                                })
                              }
                            >
                              {emp.user_status === "active"
                                ? "Deactivate"
                                : "Reactivate"}
                            </Button>
                          ) : null}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
          </div>
        ) : null}

        {/* 3. Organization & RBAC */}
        {tab === "organization" ? (
          <div className="grid gap-6 md:grid-cols-2">
            <section className="space-y-4 rounded-xl border border-line bg-surface p-5">
              <h2 className="text-sm font-semibold text-ink">
                Create Department
              </h2>
              <form onSubmit={handleCreateDept} className="flex gap-2">
                <Input
                  required
                  placeholder="Department name"
                  value={deptName}
                  onChange={(e) => setDeptName(e.target.value)}
                />
                <Input
                  required
                  placeholder="CODE"
                  value={deptCode}
                  onChange={(e) => setDeptCode(e.target.value)}
                  className="max-w-28 uppercase"
                />
                <Button type="submit">Add</Button>
              </form>

              <div className="divide-y divide-line text-xs">
                {(deptsQuery.data ?? []).map((d) => (
                  <div
                    key={d.id}
                    className="flex items-center justify-between py-2.5"
                  >
                    <div>
                      <span className="font-semibold text-ink">{d.name}</span>{" "}
                      <span className="text-muted">({d.code})</span>
                    </div>
                    <Badge tone="neutral">{d.employee_count} employees</Badge>
                  </div>
                ))}
              </div>

              <h3 className="pt-2 text-sm font-semibold text-ink">
                Create Team
              </h3>
              <form onSubmit={handleCreateTeam} className="flex gap-2">
                <select
                  required
                  value={teamDeptId}
                  onChange={(e) => setTeamDeptId(e.target.value)}
                  className="h-10 rounded-lg border border-line-strong bg-surface px-2 text-xs text-ink"
                >
                  <option value="">Department...</option>
                  {(deptsQuery.data ?? []).map((d) => (
                    <option key={d.id} value={d.id}>
                      {d.name}
                    </option>
                  ))}
                </select>
                <Input
                  required
                  placeholder="Team name"
                  value={teamName}
                  onChange={(e) => setTeamName(e.target.value)}
                />
                <Button type="submit">Add Team</Button>
              </form>
            </section>

            <section className="space-y-3 rounded-xl border border-line bg-surface p-5">
              <h2 className="text-sm font-semibold text-ink">
                Role-Based Access Control Matrix
              </h2>
              {(rolesQuery.data ?? []).map((r) => (
                <div
                  key={r.id}
                  className="rounded-lg border border-line bg-elevated/40 p-3 text-xs"
                >
                  <div className="flex items-center justify-between">
                    <strong className="text-ink">{r.name}</strong>
                    <Badge tone="brand">
                      {r.permissions.length} permissions
                    </Badge>
                  </div>
                  <p className="mt-1 text-[11px] text-muted">
                    {r.description}
                  </p>
                </div>
              ))}
            </section>
          </div>
        ) : null}

        {/* 4. Official Announcements & Moderation */}
        {tab === "moderation" ? (
          <div className="space-y-6">
            <section className="rounded-xl border border-line bg-surface p-5">
              <h2 className="mb-3 text-sm font-semibold text-ink">
                Publish Official Channel Announcement
              </h2>
              <form onSubmit={handlePublishAnnouncement} className="space-y-3">
                <select
                  required
                  value={annChannelConvId}
                  onChange={(e) => setAnnChannelConvId(e.target.value)}
                  className="h-10 w-full rounded-lg border border-line-strong bg-surface px-3 text-xs text-ink"
                >
                  <option value="">Select target channel...</option>
                  {(channelsQuery.data ?? []).map((ch) => (
                    <option key={ch.id} value={ch.conversation_id}>
                      #{ch.slug} ({ch.name})
                    </option>
                  ))}
                </select>
                <textarea
                  required
                  rows={3}
                  placeholder="Write official company or HR announcement..."
                  value={annContent}
                  onChange={(e) => setAnnContent(e.target.value)}
                  className="w-full rounded-xl border border-line-strong bg-surface p-3 text-sm text-ink"
                />
                <div className="flex justify-end">
                  <Button type="submit">Publish Announcement</Button>
                </div>
              </form>
            </section>

            <section className="rounded-xl border border-line bg-surface p-5">
              <h2 className="mb-3 text-sm font-semibold text-ink">
                Reported Content Queue
              </h2>
              {(reportsQuery.data ?? []).length === 0 ? (
                <p className="text-xs text-muted">
                  No reported messages awaiting moderation.
                </p>
              ) : (
                <div className="space-y-2.5">
                  {(reportsQuery.data ?? []).map((rep) => (
                    <div
                      key={rep.id}
                      className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-line p-3 text-xs"
                    >
                      <div>
                        <div className="font-semibold text-ink">
                          Reason: {rep.reason}{" "}
                          <Badge tone="warning">{rep.status}</Badge>
                        </div>
                        <p className="mt-1 text-muted">
                          “{rep.reported_content}” — sent by {rep.sender_name},
                          flagged by {rep.reporter_name}
                        </p>
                      </div>
                      {rep.status === "open" ? (
                        <div className="flex gap-1.5">
                          <Button
                            size="sm"
                            variant="danger"
                            onClick={() =>
                              void handleModerate(rep.id, "actioned", true)
                            }
                          >
                            Remove Message
                          </Button>
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() =>
                              void handleModerate(rep.id, "dismissed", false)
                            }
                          >
                            Dismiss
                          </Button>
                        </div>
                      ) : null}
                    </div>
                  ))}
                </div>
              )}
            </section>
          </div>
        ) : null}

        {/* 5. Security, Retention Policies & Audit Logs */}
        {tab === "security" && isSuperAdmin ? (
          <div className="space-y-6">
            <section className="rounded-xl border border-line bg-surface p-5">
              <div className="mb-3 flex items-center gap-2">
                <ShieldCheck className="h-4 w-4 text-brand" />
                <h2 className="text-sm font-semibold text-ink">
                  Data Retention & Legal Hold Policies
                </h2>
              </div>
              <div className="space-y-2.5 text-xs">
                {(retentionQuery.data ?? []).map((row) => (
                  <div
                    key={row.scope}
                    className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-line p-3"
                  >
                    <div>
                      <strong className="text-ink uppercase">
                        {row.scope.replace("_", " ")}
                      </strong>
                      <div className="text-muted">
                        Retain for {row.retention_days} days
                      </div>
                    </div>
                    <div className="flex items-center gap-3">
                      <label className="flex items-center gap-1.5">
                        <input
                          type="checkbox"
                          checked={row.allow_user_clear_history}
                          onChange={(e) =>
                            void updateRetention({
                              ...row,
                              allow_user_clear_history: e.target.checked,
                            })
                          }
                        />
                        <span>Allow user clear</span>
                      </label>
                      <label className="flex items-center gap-1.5 text-warning">
                        <input
                          type="checkbox"
                          checked={row.legal_hold_enabled}
                          onChange={(e) =>
                            void updateRetention({
                              ...row,
                              legal_hold_enabled: e.target.checked,
                            })
                          }
                        />
                        <span>Legal Hold</span>
                      </label>
                    </div>
                  </div>
                ))}
              </div>
            </section>

            <section className="rounded-xl border border-line bg-surface p-5">
              <h2 className="mb-3 text-sm font-semibold text-ink">
                Security & Compliance Audit Logs
              </h2>
              <div className="max-h-96 divide-y divide-line overflow-y-auto text-xs">
                {(auditQuery.data ?? []).map((lg) => (
                  <div
                    key={lg.id}
                    className="flex items-center justify-between py-2.5"
                  >
                    <div>
                      <span className="font-mono font-semibold text-ink">
                        {lg.action}
                      </span>{" "}
                      <span className="text-muted">
                        by {lg.actor_name} on {lg.target_type}
                      </span>
                    </div>
                    <div className="flex items-center gap-2">
                      <Badge
                        tone={
                          lg.severity === "critical"
                            ? "danger"
                            : lg.severity === "warning"
                            ? "warning"
                            : "neutral"
                        }
                      >
                        {lg.severity}
                      </Badge>
                      <span className="text-[11px] text-muted">
                        {formatRelativeTime(lg.created_at)}
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            </section>
          </div>
        ) : null}
      </div>
    </div>
  );
}
