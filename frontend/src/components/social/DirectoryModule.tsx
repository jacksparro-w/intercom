"use client";

import React, { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Building2,
  GitBranch,
  Mail,
  MessageSquare,
  Search,
  UserCheck,
} from "lucide-react";
import { ModalDialog } from "@/components/ui/ModalDialog";
import {
  Badge,
  Button,
  EmptyState,
  Input,
  UserAvatar,
} from "@/components/ui/Primitives";
import { apiFetch } from "@/lib/api";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";
import type {
  ConversationSummary,
  Department,
  EmployeeProfile,
  OrgNode,
} from "@/types/models";

function OrgTreeBranch({
  node,
  onStartChat,
}: {
  node: OrgNode;
  onStartChat: (userId: string) => void;
}) {
  return (
    <div className="pl-4">
      <div className="my-1.5 flex items-center justify-between rounded-xl border border-line bg-surface px-3.5 py-2.5">
        <div className="flex items-center gap-2.5">
          <UserAvatar
            name={node.full_name}
            avatarUrl={node.avatar_url}
            size="sm"
          />
          <div>
            <div className="text-xs font-semibold text-ink">
              {node.full_name}{" "}
              <span className="font-mono text-[11px] text-muted">
                ({node.employee_code})
              </span>
            </div>
            <div className="text-[11px] text-muted">
              {node.designation} · {node.department_name}
            </div>
          </div>
        </div>
        <Button
          size="sm"
          variant="outline"
          onClick={() => onStartChat(node.user_id)}
        >
          Message
        </Button>
      </div>
      {node.direct_reports.length > 0 ? (
        <div className="ml-3 border-l-2 border-line-strong">
          {node.direct_reports.map((child) => (
            <OrgTreeBranch
              key={child.user_id}
              node={child}
              onStartChat={onStartChat}
            />
          ))}
        </div>
      ) : null}
    </div>
  );
}

export function DirectoryModule() {
  const queryClient = useQueryClient();
  const user = useWorkspaceStore((s) => s.user);
  const setActiveModule = useWorkspaceStore((s) => s.setActiveModule);
  const selectConversation = useWorkspaceStore((s) => s.selectConversation);

  const [viewMode, setViewMode] = useState<"grid" | "hierarchy">("grid");
  const [search, setSearch] = useState("");
  const [deptFilter, setDeptFilter] = useState("");
  const [designationFilter, setDesignationFilter] = useState("");
  const [selectedEmp, setSelectedEmp] = useState<EmployeeProfile | null>(null);

  const deptsQuery = useQuery({
    queryKey: ["departments"],
    queryFn: () => apiFetch<Department[]>("/api/departments"),
  });

  const directoryQuery = useQuery({
    queryKey: ["directory", search, deptFilter, designationFilter],
    queryFn: () => {
      const p = new URLSearchParams();
      if (search.trim()) p.set("q", search.trim());
      if (deptFilter) p.set("department_id", deptFilter);
      if (designationFilter.trim())
        p.set("designation", designationFilter.trim());
      p.set("limit", "100");
      return apiFetch<{ items: EmployeeProfile[]; total: number }>(
        `/api/employees?${p.toString()}`
      );
    },
  });

  const hierarchyQuery = useQuery({
    queryKey: ["org-hierarchy"],
    queryFn: () => apiFetch<OrgNode[]>("/api/employees/hierarchy"),
    enabled: viewMode === "hierarchy",
  });

  const startDirectConversation = async (targetUserId: string) => {
    const conv = await apiFetch<ConversationSummary>(
      "/api/conversations/direct",
      {
        method: "POST",
        body: JSON.stringify({ peer_user_id: targetUserId }),
      }
    );
    await queryClient.invalidateQueries({ queryKey: ["conversations"] });
    setSelectedEmp(null);
    setActiveModule("chats");
    selectConversation(conv.id);
  };

  const employees = directoryQuery.data?.items ?? [];

  return (
    <div className="flex-1 overflow-y-auto bg-canvas p-6 pb-20 md:pb-8">
      <div className="mx-auto max-w-6xl space-y-5">
        <header className="flex flex-wrap items-center justify-between gap-4 border-b border-line pb-4">
          <div>
            <h1 className="text-lg font-semibold text-ink">
              Sagittariuz Employee Directory
            </h1>
            <p className="text-xs text-muted">
              Search colleagues, inspect reporting structures, and start direct conversations.
            </p>
          </div>
          <div className="flex gap-1 rounded-xl border border-line bg-surface p-1">
            <button
              type="button"
              onClick={() => setViewMode("grid")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium ${
                viewMode === "grid"
                  ? "bg-brand text-white"
                  : "text-muted hover:text-ink"
              }`}
            >
              <Building2 className="h-3.5 w-3.5" />
              <span>Directory Cards</span>
            </button>
            <button
              type="button"
              onClick={() => setViewMode("hierarchy")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium ${
                viewMode === "hierarchy"
                  ? "bg-brand text-white"
                  : "text-muted hover:text-ink"
              }`}
            >
              <GitBranch className="h-3.5 w-3.5" />
              <span>Org Hierarchy</span>
            </button>
          </div>
        </header>

        {viewMode === "grid" ? (
          <>
            {/* Search & Filters */}
            <div className="grid gap-3 sm:grid-cols-3">
              <div className="relative">
                <Search className="pointer-events-none absolute top-3 left-3 h-4 w-4 text-muted" />
                <Input
                  placeholder="Search name, ID, or email..."
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  className="pl-9"
                />
              </div>
              <select
                value={deptFilter}
                onChange={(e) => setDeptFilter(e.target.value)}
                aria-label="Filter by department"
                className="h-10 rounded-lg border border-line-strong bg-surface px-3 text-sm text-ink"
              >
                <option value="">All Departments</option>
                {(deptsQuery.data ?? []).map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name} ({d.employee_count})
                  </option>
                ))}
              </select>
              <Input
                placeholder="Filter by designation..."
                value={designationFilter}
                onChange={(e) => setDesignationFilter(e.target.value)}
              />
            </div>

            {employees.length === 0 ? (
              <EmptyState
                icon={<UserCheck className="h-6 w-6" />}
                title="No matching employees"
                description="Try adjusting your department or designation filter."
              />
            ) : (
              <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                {employees.map((emp) => (
                  <div
                    key={emp.user_id}
                    className="flex flex-col justify-between rounded-xl border border-line bg-surface p-4 transition hover:border-brand/50"
                  >
                    <div>
                      <div className="flex items-start justify-between gap-2">
                        <div className="flex items-center gap-3">
                          <UserAvatar
                            name={emp.full_name}
                            avatarUrl={emp.avatar_url}
                            isOnline={emp.is_online}
                            size="md"
                          />
                          <div>
                            <h3 className="text-sm font-semibold text-ink">
                              {emp.full_name}
                            </h3>
                            <p className="font-mono text-[11px] text-muted">
                              {emp.employee_code}
                            </p>
                          </div>
                        </div>
                        <Badge
                          tone={
                            emp.availability_status === "available"
                              ? "success"
                              : emp.availability_status === "busy"
                              ? "warning"
                              : "neutral"
                          }
                        >
                          {emp.availability_status.replace("_", " ")}
                        </Badge>
                      </div>

                      <div className="mt-3 space-y-1 text-xs text-muted">
                        <div className="font-medium text-ink">
                          {emp.designation}
                        </div>
                        <div>
                          Dept:{" "}
                          <strong className="font-medium text-ink">
                            {emp.department_name ?? "Unassigned"}
                          </strong>
                        </div>
                        <div className="flex items-center gap-1.5 truncate">
                          <Mail className="h-3.5 w-3.5 shrink-0" />
                          <span className="truncate">{emp.email}</span>
                        </div>
                        {emp.manager_name ? (
                          <div>Reports to: {emp.manager_name}</div>
                        ) : null}
                      </div>
                    </div>

                    <div className="mt-4 flex items-center justify-between border-t border-line pt-3">
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => setSelectedEmp(emp)}
                      >
                        View Profile
                      </Button>
                      {emp.user_id !== user?.id ? (
                        <Button
                          size="sm"
                          onClick={() =>
                            void startDirectConversation(emp.user_id)
                          }
                        >
                          <MessageSquare className="h-3.5 w-3.5" />
                          <span>Chat</span>
                        </Button>
                      ) : null}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </>
        ) : (
          <div className="space-y-2">
            {(hierarchyQuery.data ?? []).map((rootNode) => (
              <OrgTreeBranch
                key={rootNode.user_id}
                node={rootNode}
                onStartChat={(uid) => void startDirectConversation(uid)}
              />
            ))}
          </div>
        )}
      </div>

      {/* Employee Profile Modal */}
      <ModalDialog
        open={Boolean(selectedEmp)}
        onClose={() => setSelectedEmp(null)}
        title={selectedEmp?.full_name ?? "Employee Profile"}
        description={
          selectedEmp
            ? `${selectedEmp.employee_code} · ${selectedEmp.designation}`
            : undefined
        }
      >
        {selectedEmp ? (
          <div className="space-y-3 text-xs">
            <div className="flex items-center gap-3">
              <UserAvatar
                name={selectedEmp.full_name}
                avatarUrl={selectedEmp.avatar_url}
                isOnline={selectedEmp.is_online}
                size="lg"
              />
              <div>
                <div className="text-sm font-semibold text-ink">
                  {selectedEmp.full_name}
                </div>
                <div className="text-muted">{selectedEmp.email}</div>
                {selectedEmp.status_text ? (
                  <div className="mt-1 text-brand">
                    “{selectedEmp.status_text}”
                  </div>
                ) : null}
              </div>
            </div>

            <div className="grid grid-cols-2 gap-2 rounded-xl border border-line bg-elevated/50 p-3">
              <div>
                <span className="text-muted">Department:</span>
                <div className="font-medium text-ink">
                  {selectedEmp.department_name ?? "—"}
                </div>
              </div>
              <div>
                <span className="text-muted">Reporting Manager:</span>
                <div className="font-medium text-ink">
                  {selectedEmp.manager_name ?? "Executive Leadership"}
                </div>
              </div>
              <div>
                <span className="text-muted">Office:</span>
                <div className="font-medium text-ink">
                  {selectedEmp.location_office ?? "Sagittariuz"}
                </div>
              </div>
              <div>
                <span className="text-muted">Contact Number:</span>
                <div className="font-medium text-ink">
                  {selectedEmp.contact_number ??
                    "Hidden per employee privacy policy"}
                </div>
              </div>
            </div>

            {selectedEmp.user_id !== user?.id ? (
              <div className="flex justify-end">
                <Button
                  onClick={() =>
                    void startDirectConversation(selectedEmp.user_id)
                  }
                >
                  Start Direct Conversation
                </Button>
              </div>
            ) : null}
          </div>
        ) : null}
      </ModalDialog>
    </div>
  );
}
