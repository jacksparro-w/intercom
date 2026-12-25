import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { PocketModule } from "@/components/social/PocketModule";

vi.mock("@/lib/api", () => ({
  apiFetch: vi.fn().mockResolvedValue({
    items: [
      {
        id: "pk-1",
        item_type: "note",
        folder: "Architecture",
        tags: ["security"],
        title: "Zero Trust Notes",
        content: "Private checklist",
        url: null,
        file_id: null,
        file_name: null,
        file_url: null,
        source_message_id: null,
        is_pinned: true,
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
      },
    ],
    folders: ["Architecture"],
    tags: ["security"],
  }),
  uploadFileWithProgress: vi.fn(),
  ApiError: class extends Error {
    detail = "err";
  },
}));

describe("Phase 3 — Pocket Personal Storage UI", () => {
  it("renders owner-only Pocket notes, folders, and tags", async () => {
    const qc = new QueryClient();
    render(
      <QueryClientProvider client={qc}>
        <PocketModule />
      </QueryClientProvider>
    );

    expect(await screen.findByText("Zero Trust Notes")).toBeInTheDocument();
    expect(screen.getAllByText("Architecture").length).toBeGreaterThan(0);
    expect(screen.getByText("#security")).toBeInTheDocument();
  });
});
