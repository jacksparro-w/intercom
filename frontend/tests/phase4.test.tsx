import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { MeetingsModule } from "@/components/rtc/MeetingsModule";
import { LiveKitCallOverlay } from "@/components/rtc/LiveKitCallOverlay";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";

vi.mock("@/lib/api", () => ({
  apiFetch: vi.fn().mockImplementation((url: string) => {
    if (url.startsWith("/api/meetings")) {
      return Promise.resolve([
        {
          id: "m-1",
          host_id: "u-1",
          host_name: "Ananya Sharma",
          conversation_id: "c-1",
          title: "Q1 Product & Engineering Sync",
          description: "Reviewing milestones",
          meeting_code: "SGZ-Q1-SYNC",
          join_url: "http://localhost:3000/?meeting=SGZ-Q1-SYNC",
          livekit_room: "meeting-sgz-q1-sync",
          status: "scheduled",
          is_instant: false,
          waiting_room_enabled: false,
          allow_screen_share: true,
          recording_enabled: false,
          access_level: "organization",
          scheduled_start: new Date().toISOString(),
          scheduled_end: new Date().toISOString(),
          my_role: "host",
          my_admission_status: "admitted",
          participants: [],
        },
      ]);
    }
    return Promise.resolve({ items: [] });
  }),
  ApiError: class extends Error {
    detail = "err";
  },
}));

describe("Phase 4 — Calls & Meetings UI", () => {
  it("renders scheduled meetings with join code and host controls", async () => {
    const qc = new QueryClient();
    render(
      <QueryClientProvider client={qc}>
        <MeetingsModule />
      </QueryClientProvider>
    );

    expect(
      await screen.findByText("Q1 Product & Engineering Sync")
    ).toBeInTheDocument();
    expect(screen.getByText("SGZ-Q1-SYNC")).toBeInTheDocument();
    expect(screen.getByText("Join")).toBeInTheDocument();
  });

  it("displays incoming call alert with Accept and Decline controls", () => {
    useWorkspaceStore.setState({
      incomingCall: {
        callId: "call-99",
        conversationId: "conv-1",
        initiatorId: "u-2",
        initiatorName: "Vikram Rao",
        callType: "video",
        isGroupCall: false,
      },
      activeCall: null,
    });

    render(<LiveKitCallOverlay />);
    expect(screen.getByText("Vikram Rao")).toBeInTheDocument();
    expect(screen.getByText("Accept")).toBeInTheDocument();
    expect(screen.getByText("Decline")).toBeInTheDocument();
    useWorkspaceStore.setState({ incomingCall: null });
  });
});
