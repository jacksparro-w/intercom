"use client";

import React, { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Phone,
  PhoneIncoming,
  PhoneMissed,
  PhoneOutgoing,
  Video,
} from "lucide-react";
import {
  Badge,
  Button,
  EmptyState,
  UserAvatar,
} from "@/components/ui/Primitives";
import { ApiError, apiFetch } from "@/lib/api";
import { formatRelativeTime } from "@/lib/utils";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";
import type {
  CallItem,
  ConversationSummary,
  EmployeeProfile,
} from "@/types/models";

export function CallsModule() {
  const user = useWorkspaceStore((s) => s.user);
  const setActiveCall = useWorkspaceStore((s) => s.setActiveCall);

  const [missedOnly, setMissedOnly] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const callsQuery = useQuery({
    queryKey: ["calls", missedOnly],
    queryFn: () =>
      apiFetch<CallItem[]>(`/api/calls?missed_only=${missedOnly}`),
  });

  const colleaguesQuery = useQuery({
    queryKey: ["employees-quick-call"],
    queryFn: () =>
      apiFetch<{ items: EmployeeProfile[] }>("/api/employees?limit=40"),
  });

  const dialColleague = async (
    peerUserId: string,
    peerName: string,
    callType: "audio" | "video"
  ) => {
    setError(null);
    try {
      const dm = await apiFetch<ConversationSummary>(
        "/api/conversations/direct",
        {
          method: "POST",
          body: JSON.stringify({ peer_user_id: peerUserId }),
        }
      );
      const res = await apiFetch<{
        call: { id: string; livekit_room: string };
        token: string;
        livekit_ws_url: string;
      }>("/api/calls/start", {
        method: "POST",
        body: JSON.stringify({
          conversation_id: dm.id,
          call_type: callType,
        }),
      });
      setActiveCall({
        callId: res.call.id,
        title: `${callType === "video" ? "Video" : "Audio"} Call · ${peerName}`,
        roomName: res.call.livekit_room,
        token: res.token,
        livekitUrl: res.livekit_ws_url,
        callType,
        isMeeting: false,
      });
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Unable to place call.");
    }
  };

  const calls = callsQuery.data ?? [];

  return (
    <div className="flex-1 overflow-y-auto bg-canvas p-6 pb-20 md:pb-8">
      <div className="mx-auto max-w-5xl space-y-6">
        <header className="flex flex-wrap items-center justify-between gap-4 border-b border-line pb-4">
          <div>
            <h1 className="text-lg font-semibold text-ink">
              Voice & Video Calls
            </h1>
            <p className="text-xs text-muted">
              Encrypted WebRTC calls powered by LiveKit with short-lived session tokens.
            </p>
          </div>
          <div className="flex gap-1 rounded-xl border border-line bg-surface p-1">
            <button
              type="button"
              onClick={() => setMissedOnly(false)}
              className={`rounded-lg px-3 py-1.5 text-xs font-medium ${
                !missedOnly ? "bg-brand text-white" : "text-muted"
              }`}
            >
              All Calls
            </button>
            <button
              type="button"
              onClick={() => setMissedOnly(true)}
              className={`rounded-lg px-3 py-1.5 text-xs font-medium ${
                missedOnly ? "bg-brand text-white" : "text-muted"
              }`}
            >
              Missed Calls
            </button>
          </div>
        </header>

        {error ? (
          <div className="rounded-xl border border-danger/30 bg-danger/10 px-4 py-2.5 text-xs text-danger">
            {error}
          </div>
        ) : null}

        {/* Quick Dial Colleagues */}
        <section>
          <h2 className="mb-3 text-xs font-semibold uppercase tracking-wider text-muted">
            Quick Dial Colleagues
          </h2>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {(colleaguesQuery.data?.items ?? [])
              .filter((c) => c.user_id !== user?.id)
              .slice(0, 6)
              .map((emp) => (
                <div
                  key={emp.user_id}
                  className="flex items-center justify-between rounded-xl border border-line bg-surface p-3"
                >
                  <div className="flex min-w-0 items-center gap-2.5">
                    <UserAvatar
                      name={emp.full_name}
                      avatarUrl={emp.avatar_url}
                      isOnline={emp.is_online}
                      size="sm"
                    />
                    <div className="min-w-0">
                      <div className="truncate text-xs font-semibold text-ink">
                        {emp.full_name}
                      </div>
                      <div className="truncate text-[11px] text-muted">
                        {emp.designation}
                      </div>
                    </div>
                  </div>
                  <div className="flex gap-1">
                    <Button
                      size="icon"
                      variant="outline"
                      aria-label={`Audio call ${emp.full_name}`}
                      onClick={() =>
                        void dialColleague(emp.user_id, emp.full_name, "audio")
                      }
                    >
                      <Phone className="h-3.5 w-3.5" />
                    </Button>
                    <Button
                      size="icon"
                      aria-label={`Video call ${emp.full_name}`}
                      onClick={() =>
                        void dialColleague(emp.user_id, emp.full_name, "video")
                      }
                    >
                      <Video className="h-3.5 w-3.5" />
                    </Button>
                  </div>
                </div>
              ))}
          </div>
        </section>

        {/* Call History */}
        <section>
          <h2 className="mb-3 text-xs font-semibold uppercase tracking-wider text-muted">
            Recent Call History
          </h2>
          {calls.length === 0 ? (
            <EmptyState
              icon={<Phone className="h-6 w-6" />}
              title="No call logs yet"
              description="Start an audio or video call above or from any chat header."
            />
          ) : (
            <div className="divide-y divide-line rounded-xl border border-line bg-surface">
              {calls.map((c) => {
                const outgoing = c.initiator_id === user?.id;
                return (
                  <div
                    key={c.id}
                    className="flex items-center justify-between px-4 py-3 text-xs"
                  >
                    <div className="flex items-center gap-3">
                      {c.status === "missed" ? (
                        <PhoneMissed className="h-4 w-4 text-danger" />
                      ) : outgoing ? (
                        <PhoneOutgoing className="h-4 w-4 text-brand" />
                      ) : (
                        <PhoneIncoming className="h-4 w-4 text-success" />
                      )}
                      <div>
                        <div className="font-semibold text-ink">
                          {c.participants
                            .map((p) => p.full_name)
                            .join(", ")}
                        </div>
                        <div className="text-[11px] text-muted">
                          {c.call_type.toUpperCase()} ·{" "}
                          {formatRelativeTime(c.created_at)} ·{" "}
                          {c.duration_seconds > 0
                            ? `${c.duration_seconds}s`
                            : c.status}
                        </div>
                      </div>
                    </div>
                    <Badge
                      tone={
                        c.status === "missed"
                          ? "danger"
                          : c.status === "active"
                          ? "success"
                          : "neutral"
                      }
                    >
                      {c.status}
                    </Badge>
                  </div>
                );
              })}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
