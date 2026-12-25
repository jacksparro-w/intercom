"use client";

import React, { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Bell, BellRing, CheckCheck } from "lucide-react";
import { ModalDialog } from "@/components/ui/ModalDialog";
import { Badge, Button, EmptyState } from "@/components/ui/Primitives";
import { apiFetch } from "@/lib/api";
import { formatRelativeTime } from "@/lib/utils";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";
import type { NotificationItem } from "@/types/models";

export function NotificationsModal({
  notifications,
  unreadCount,
}: {
  notifications: NotificationItem[];
  unreadCount: number;
}) {
  const queryClient = useQueryClient();
  const open = useWorkspaceStore((s) => s.notificationsDrawerOpen);
  const setOpen = useWorkspaceStore((s) => s.setNotificationsDrawerOpen);
  const setActiveModule = useWorkspaceStore((s) => s.setActiveModule);
  const selectConversation = useWorkspaceStore((s) => s.selectConversation);

  const [pushStatus, setPushStatus] = useState<string | null>(null);

  const enableBrowserPush = async () => {
    if (typeof window === "undefined" || !("Notification" in window)) {
      setPushStatus("Browser notifications are not supported in this runtime.");
      return;
    }
    const perm = await Notification.requestPermission();
    if (perm === "granted") {
      await apiFetch("/api/notifications/push-subscription", {
        method: "POST",
        body: JSON.stringify({
          subscription: { browser_permission: "granted", ts: Date.now() },
        }),
      });
      setPushStatus("Browser push notifications enabled for this device.");
    } else {
      setPushStatus("Notification permission was not granted.");
    }
  };

  const markOneRead = async (n: NotificationItem) => {
    if (!n.read_at) {
      await apiFetch(`/api/notifications/${n.id}/read`, { method: "POST" });
      await queryClient.invalidateQueries({ queryKey: ["notifications"] });
    }
    const convId =
      typeof n.payload?.conversation_id === "string"
        ? n.payload.conversation_id
        : null;
    if (convId) {
      setActiveModule(
        n.type === "announcement"
          ? "channels"
          : n.type === "group_message"
          ? "groups"
          : "chats"
      );
      selectConversation(convId);
      setOpen(false);
    } else if (n.type.startsWith("meeting")) {
      setActiveModule("meetings");
      setOpen(false);
    } else if (n.type === "story") {
      setActiveModule("stories");
      setOpen(false);
    }
  };

  const markAllRead = async () => {
    await apiFetch("/api/notifications/read-all", { method: "POST" });
    await queryClient.invalidateQueries({ queryKey: ["notifications"] });
  };

  return (
    <ModalDialog
      open={open}
      onClose={() => setOpen(false)}
      title={`Notifications (${unreadCount} unread)`}
      description="Real-time alerts for messages, mentions, calls, meetings, announcements, polls, and stories."
    >
      <div className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <Button
            size="sm"
            variant="outline"
            onClick={() => void enableBrowserPush()}
          >
            <BellRing className="h-3.5 w-3.5" />
            <span>Enable Browser Push</span>
          </Button>
          {unreadCount > 0 ? (
            <Button
              size="sm"
              variant="secondary"
              onClick={() => void markAllRead()}
            >
              <CheckCheck className="h-3.5 w-3.5" />
              <span>Mark All as Read</span>
            </Button>
          ) : null}
        </div>

        {pushStatus ? (
          <div className="rounded-lg bg-elevated px-3 py-1.5 text-xs text-muted">
            {pushStatus}
          </div>
        ) : null}

        {notifications.length === 0 ? (
          <EmptyState
            icon={<Bell className="h-5 w-5" />}
            title="You are all caught up"
            description="New messages, mentions, calls, and announcements appear here instantly."
          />
        ) : (
          <div className="max-h-96 space-y-2 overflow-y-auto">
            {notifications.map((n) => (
              <button
                key={n.id}
                type="button"
                onClick={() => void markOneRead(n)}
                className={`w-full rounded-xl border p-3 text-left text-xs transition ${
                  n.read_at
                    ? "border-line bg-surface"
                    : "border-brand/40 bg-brand/8"
                }`}
              >
                <div className="mb-1 flex items-center justify-between gap-2">
                  <Badge tone={n.read_at ? "neutral" : "brand"}>
                    {n.type.replace("_", " ")}
                  </Badge>
                  <span className="text-[11px] text-muted">
                    {formatRelativeTime(n.created_at)}
                  </span>
                </div>
                <div className="font-semibold text-ink">{n.title}</div>
                <p className="mt-0.5 text-muted">{n.body}</p>
              </button>
            ))}
          </div>
        )}
      </div>
    </ModalDialog>
  );
}

export function useNotificationsFeed(enabled: boolean) {
  return useQuery({
    queryKey: ["notifications"],
    queryFn: () =>
      apiFetch<{ unread_count: number; items: NotificationItem[] }>(
        "/api/notifications"
      ),
    enabled,
  });
}
