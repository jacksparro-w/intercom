"use client";

import React, { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CalendarPlus,
  CircleDot,
  Copy,
  Link2,
  MessageSquare,
  Shield,
  Users,
  Video,
  Zap,
} from "lucide-react";
import { ModalDialog } from "@/components/ui/ModalDialog";
import {
  Badge,
  Button,
  EmptyState,
  Input,
} from "@/components/ui/Primitives";
import { ApiError, apiFetch } from "@/lib/api";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";
import type { EmployeeProfile, MeetingItem } from "@/types/models";

export function MeetingsModule() {
  const queryClient = useQueryClient();
  const user = useWorkspaceStore((s) => s.user);
  const setActiveCall = useWorkspaceStore((s) => s.setActiveCall);
  const setActiveModule = useWorkspaceStore((s) => s.setActiveModule);
  const selectConversation = useWorkspaceStore((s) => s.selectConversation);

  const [scheduleOpen, setScheduleOpen] = useState(false);
  const [joinCodeInput, setJoinCodeInput] = useState("");
  const [manageMeeting, setManageMeeting] = useState<MeetingItem | null>(null);
  const [banner, setBanner] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Schedule form state
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [startTime, setStartTime] = useState("");
  const [endTime, setEndTime] = useState("");
  const [waitingRoom, setWaitingRoom] = useState(false);
  const [accessLevel, setAccessLevel] = useState("organization");
  const [inviteeIds, setInviteeIds] = useState<string[]>([]);
  const [submitting, setSubmitting] = useState(false);

  const meetingsQuery = useQuery({
    queryKey: ["meetings"],
    queryFn: () => apiFetch<MeetingItem[]>("/api/meetings"),
  });

  const employeesQuery = useQuery({
    queryKey: ["employees-meeting-invite"],
    queryFn: () =>
      apiFetch<{ items: EmployeeProfile[] }>("/api/employees?limit=100"),
    enabled: scheduleOpen,
  });

  const joinMeetingById = async (meeting: MeetingItem) => {
    setError(null);
    try {
      const res = await apiFetch<{
        status: "joined" | "waiting_room";
        meeting: MeetingItem;
        token: string | null;
        livekit_ws_url?: string;
      }>(`/api/meetings/${meeting.id}/join`, { method: "POST" });

      if (res.status === "waiting_room" || !res.token) {
        setBanner(
          `You are in the waiting room for "${meeting.title}". The host has been notified.`
        );
        return;
      }

      setActiveCall({
        meetingId: meeting.id,
        title: `${meeting.title} (${meeting.meeting_code})`,
        roomName: meeting.livekit_room,
        token: res.token,
        livekitUrl: res.livekit_ws_url ?? "ws://localhost:7880",
        callType: "video",
        isMeeting: true,
      });
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Unable to join meeting.");
    }
  };

  const handleInstantMeeting = async () => {
    setError(null);
    try {
      const mtg = await apiFetch<MeetingItem>("/api/meetings", {
        method: "POST",
        body: JSON.stringify({
          title: `${user?.profile?.full_name ?? "Team"}'s Instant Meeting`,
          is_instant: true,
          access_level: "organization",
        }),
      });
      await queryClient.invalidateQueries({ queryKey: ["meetings"] });
      await joinMeetingById(mtg);
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.detail
          : "Failed to start instant meeting."
      );
    }
  };

  const handleScheduleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      await apiFetch<MeetingItem>("/api/meetings", {
        method: "POST",
        body: JSON.stringify({
          title,
          description: description || null,
          is_instant: false,
          scheduled_start: startTime ? new Date(startTime).toISOString() : null,
          scheduled_end: endTime ? new Date(endTime).toISOString() : null,
          waiting_room_enabled: waitingRoom,
          access_level: accessLevel,
          invitee_ids: inviteeIds,
        }),
      });
      setTitle("");
      setDescription("");
      setInviteeIds([]);
      setScheduleOpen(false);
      await queryClient.invalidateQueries({ queryKey: ["meetings"] });
      setBanner("Meeting scheduled and invitations sent.");
    } catch (err) {
      setError(
        err instanceof ApiError ? err.detail : "Failed to schedule meeting."
      );
    } finally {
      setSubmitting(false);
    }
  };

  const handleJoinByCode = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!joinCodeInput.trim()) return;
    setError(null);
    try {
      const mtg = await apiFetch<MeetingItem>(
        `/api/meetings/code/${encodeURIComponent(joinCodeInput.trim())}`
      );
      await joinMeetingById(mtg);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Invalid meeting code.");
    }
  };

  const runHostControl = async (
    meetingId: string,
    action: string,
    targetUserId?: string
  ) => {
    try {
      const updated = await apiFetch<MeetingItem>(
        `/api/meetings/${meetingId}/host-control`,
        {
          method: "POST",
          body: JSON.stringify({
            action,
            target_user_id: targetUserId ?? null,
          }),
        }
      );
      setManageMeeting(updated);
      await queryClient.invalidateQueries({ queryKey: ["meetings"] });
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Host control failed.");
    }
  };

  const admitAttendee = async (meetingId: string, targetUserId: string) => {
    const updated = await apiFetch<MeetingItem>(
      `/api/meetings/${meetingId}/admit/${targetUserId}`,
      { method: "POST" }
    );
    setManageMeeting(updated);
    await queryClient.invalidateQueries({ queryKey: ["meetings"] });
  };

  const meetings = meetingsQuery.data ?? [];

  return (
    <div className="flex-1 overflow-y-auto bg-canvas p-6 pb-20 md:pb-8">
      <div className="mx-auto max-w-5xl space-y-6">
        <header className="flex flex-wrap items-center justify-between gap-4 border-b border-line pb-4">
          <div>
            <h1 className="text-lg font-semibold text-ink">
              Meetings & Video Conferencing
            </h1>
            <p className="text-xs text-muted">
              Schedule company meetings, generate join links, manage waiting rooms, share screens, and chat.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" onClick={() => void handleInstantMeeting()}>
              <Zap className="h-4 w-4 text-brand" />
              <span>Instant Meeting</span>
            </Button>
            <Button
              id="schedule-meeting-btn"
              onClick={() => setScheduleOpen(true)}
            >
              <CalendarPlus className="h-4 w-4" />
              <span>Schedule Meeting</span>
            </Button>
          </div>
        </header>

        {banner ? (
          <div className="rounded-xl border border-brand/30 bg-brand/10 px-4 py-2.5 text-xs text-ink">
            {banner}
          </div>
        ) : null}
        {error ? (
          <div className="rounded-xl border border-danger/30 bg-danger/10 px-4 py-2.5 text-xs text-danger">
            {error}
          </div>
        ) : null}

        {/* Join by Unique Code */}
        <form
          onSubmit={handleJoinByCode}
          className="flex flex-wrap items-center gap-2 rounded-xl border border-line bg-surface p-4"
        >
          <Link2 className="h-4 w-4 text-brand" />
          <Input
            placeholder="Enter meeting code (e.g. SGZ-Q1-SYNC)..."
            value={joinCodeInput}
            onChange={(e) => setJoinCodeInput(e.target.value)}
            className="max-w-xs font-mono text-xs uppercase"
          />
          <Button type="submit" size="sm">
            Join with Code
          </Button>
        </form>

        {/* Meetings List */}
        {meetings.length === 0 ? (
          <EmptyState
            icon={<Video className="h-6 w-6" />}
            title="No meetings scheduled"
            description="Launch an instant meeting or schedule a session with colleagues."
          />
        ) : (
          <div className="grid gap-4 md:grid-cols-2">
            {meetings.map((m) => {
              const isHost =
                m.host_id === user?.id ||
                m.my_role === "host" ||
                m.my_role === "cohost";
              return (
                <article
                  key={m.id}
                  className="flex flex-col justify-between rounded-xl border border-line bg-surface p-4"
                >
                  <div>
                    <div className="mb-2 flex items-center justify-between gap-2">
                      <Badge
                        tone={
                          m.status === "live"
                            ? "success"
                            : m.status === "scheduled"
                            ? "brand"
                            : "neutral"
                        }
                      >
                        {m.status.toUpperCase()}
                      </Badge>
                      <span className="font-mono text-xs text-muted">
                        {m.meeting_code}
                      </span>
                    </div>

                    <h3 className="text-sm font-semibold text-ink">
                      {m.title}
                    </h3>
                    {m.description ? (
                      <p className="mt-1 text-xs text-muted line-clamp-2">
                        {m.description}
                      </p>
                    ) : null}

                    <div className="mt-3 space-y-1 text-xs text-muted">
                      <div>
                        When:{" "}
                        <strong className="font-medium text-ink">
                          {new Date(m.scheduled_start).toLocaleString()}
                        </strong>
                      </div>
                      <div>
                        Host: {m.host_name} · {m.participants.length} invited
                      </div>
                      {m.recording_enabled ? (
                        <div className="inline-flex items-center gap-1 font-semibold text-danger">
                          <CircleDot className="h-3 w-3" />
                          Recording active (participants notified)
                        </div>
                      ) : null}
                    </div>
                  </div>

                  <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-line pt-3">
                    <div className="flex gap-1.5">
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => {
                          void navigator.clipboard?.writeText(m.join_url);
                          setBanner(`Copied join link: ${m.join_url}`);
                        }}
                      >
                        <Copy className="h-3.5 w-3.5" />
                        <span>Link</span>
                      </Button>

                      {m.conversation_id ? (
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => {
                            setActiveModule("chats");
                            selectConversation(m.conversation_id);
                          }}
                        >
                          <MessageSquare className="h-3.5 w-3.5" />
                          <span>Chat</span>
                        </Button>
                      ) : null}

                      {isHost ? (
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => setManageMeeting(m)}
                        >
                          <Shield className="h-3.5 w-3.5" />
                          <span>Host</span>
                        </Button>
                      ) : null}
                    </div>

                    {m.status !== "ended" ? (
                      <Button
                        size="sm"
                        onClick={() => void joinMeetingById(m)}
                      >
                        <Video className="h-3.5 w-3.5" />
                        <span>Join</span>
                      </Button>
                    ) : null}
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </div>

      {/* Schedule Meeting Modal */}
      <ModalDialog
        open={scheduleOpen}
        onClose={() => setScheduleOpen(false)}
        title="Schedule Enterprise Meeting"
        description="Invite Sagittariuz colleagues and generate an authenticated browser meeting link."
      >
        <form onSubmit={handleScheduleSubmit} className="space-y-3.5">
          <div>
            <label
              htmlFor="mtg-title"
              className="mb-1 block text-xs font-medium text-ink"
            >
              Meeting title
            </label>
            <Input
              id="mtg-title"
              required
              placeholder="Sprint Planning & Demo"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
            />
          </div>
          <div>
            <label
              htmlFor="mtg-desc"
              className="mb-1 block text-xs font-medium text-ink"
            >
              Agenda / description
            </label>
            <Input
              id="mtg-desc"
              placeholder="Objectives and pre-reads..."
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label
                htmlFor="mtg-start"
                className="mb-1 block text-xs font-medium text-ink"
              >
                Start date & time
              </label>
              <Input
                id="mtg-start"
                type="datetime-local"
                value={startTime}
                onChange={(e) => setStartTime(e.target.value)}
              />
            </div>
            <div>
              <label
                htmlFor="mtg-end"
                className="mb-1 block text-xs font-medium text-ink"
              >
                End date & time
              </label>
              <Input
                id="mtg-end"
                type="datetime-local"
                value={endTime}
                onChange={(e) => setEndTime(e.target.value)}
              />
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3 text-xs">
            <div>
              <label className="mb-1 block font-medium text-ink">
                Access permissions
              </label>
              <select
                value={accessLevel}
                onChange={(e) => setAccessLevel(e.target.value)}
                className="h-9 w-full rounded-lg border border-line-strong bg-surface px-2.5 text-xs text-ink"
              >
                <option value="organization">All company employees</option>
                <option value="invited_only">Invited participants only</option>
              </select>
            </div>
            <label className="flex items-center justify-between rounded-lg border border-line px-3 py-2">
              <span>Enable Waiting Room</span>
              <input
                type="checkbox"
                checked={waitingRoom}
                onChange={(e) => setWaitingRoom(e.target.checked)}
              />
            </label>
          </div>

          <div>
            <div className="mb-1 text-xs font-medium text-ink">
              Invite employees ({inviteeIds.length} selected)
            </div>
            <div className="max-h-40 space-y-1 overflow-y-auto rounded-lg border border-line p-2 text-xs">
              {(employeesQuery.data?.items ?? [])
                .filter((emp) => emp.user_id !== user?.id)
                .map((emp) => (
                  <label
                    key={emp.user_id}
                    className="flex cursor-pointer items-center justify-between rounded px-2 py-1 hover:bg-elevated"
                  >
                    <span>
                      {emp.full_name} ({emp.designation})
                    </span>
                    <input
                      type="checkbox"
                      checked={inviteeIds.includes(emp.user_id)}
                      onChange={(e) =>
                        setInviteeIds((prev) =>
                          e.target.checked
                            ? [...prev, emp.user_id]
                            : prev.filter((x) => x !== emp.user_id)
                        )
                      }
                    />
                  </label>
                ))}
            </div>
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <Button
              type="button"
              variant="ghost"
              onClick={() => setScheduleOpen(false)}
            >
              Cancel
            </Button>
            <Button
              id="create-meeting-submit"
              type="submit"
              loading={submitting}
            >
              Schedule Meeting
            </Button>
          </div>
        </form>
      </ModalDialog>

      {/* Host Controls & Waiting Room Modal */}
      <ModalDialog
        open={Boolean(manageMeeting)}
        onClose={() => setManageMeeting(null)}
        title={`Host Controls · ${manageMeeting?.title ?? ""}`}
        description="Admit waiting room attendees, manage participant audio, or control authorized recording."
      >
        {manageMeeting ? (
          <div className="space-y-4 text-xs">
            <div className="flex flex-wrap gap-2">
              <Button
                size="sm"
                variant={manageMeeting.recording_enabled ? "danger" : "outline"}
                onClick={() =>
                  void runHostControl(
                    manageMeeting.id,
                    manageMeeting.recording_enabled
                      ? "stop_recording"
                      : "start_recording"
                  )
                }
              >
                {manageMeeting.recording_enabled
                  ? "Stop Recording"
                  : "Start Recording (Notify All)"}
              </Button>
              {manageMeeting.status !== "ended" ? (
                <Button
                  size="sm"
                  variant="danger"
                  onClick={() =>
                    void runHostControl(manageMeeting.id, "end_meeting")
                  }
                >
                  End Meeting for All
                </Button>
              ) : null}
            </div>

            <div className="space-y-1.5">
              <div className="flex items-center gap-1.5 font-semibold text-ink">
                <Users className="h-3.5 w-3.5 text-brand" />
                <span>Participants ({manageMeeting.participants.length})</span>
              </div>
              {manageMeeting.participants.map((p) => (
                <div
                  key={p.user_id}
                  className="flex items-center justify-between rounded-lg border border-line px-3 py-2"
                >
                  <div>
                    <div className="font-medium text-ink">{p.full_name}</div>
                    <div className="text-[11px] text-muted">
                      {p.role} · {p.admission_status}
                    </div>
                  </div>
                  <div className="flex gap-1">
                    {p.admission_status === "waiting" ? (
                      <Button
                        size="sm"
                        onClick={() =>
                          void admitAttendee(manageMeeting.id, p.user_id)
                        }
                      >
                        Admit
                      </Button>
                    ) : null}
                    {p.user_id !== manageMeeting.host_id ? (
                      <>
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() =>
                            void runHostControl(
                              manageMeeting.id,
                              "mute_participant",
                              p.user_id
                            )
                          }
                        >
                          Mute
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() =>
                            void runHostControl(
                              manageMeeting.id,
                              "remove_participant",
                              p.user_id
                            )
                          }
                        >
                          Remove
                        </Button>
                      </>
                    ) : null}
                  </div>
                </div>
              ))}
            </div>
          </div>
        ) : null}
      </ModalDialog>
    </div>
  );
}
