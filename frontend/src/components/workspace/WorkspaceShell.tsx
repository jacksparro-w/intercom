"use client";

import React, { useEffect } from "react";
import { useRouter } from "next/navigation";
import { Loader2 } from "lucide-react";
import { AdminDashboardModule } from "@/components/admin/AdminDashboardModule";
import { FilesModule } from "@/components/files/FilesModule";
import { ChatThreadPanel } from "@/components/messaging/ChatThreadPanel";
import { ConversationListPanel } from "@/components/messaging/ConversationListPanel";
import { CallsModule } from "@/components/rtc/CallsModule";
import { LiveKitCallOverlay } from "@/components/rtc/LiveKitCallOverlay";
import { MeetingsModule } from "@/components/rtc/MeetingsModule";
import { DirectoryModule } from "@/components/social/DirectoryModule";
import { PocketModule } from "@/components/social/PocketModule";
import { StoriesModule } from "@/components/social/StoriesModule";
import { GlobalSearchModal } from "@/components/workspace/GlobalSearchModal";
import { LeftSidebar } from "@/components/workspace/LeftSidebar";
import {
  NotificationsModal,
  useNotificationsFeed,
} from "@/components/workspace/NotificationsModal";
import { SettingsModule } from "@/components/workspace/SettingsModule";
import { useRealtimeSocket } from "@/hooks/useRealtimeSocket";
import { cn } from "@/lib/utils";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";

export function WorkspaceShell() {
  const router = useRouter();
  const user = useWorkspaceStore((s) => s.user);
  const authChecked = useWorkspaceStore((s) => s.authChecked);
  const activeModule = useWorkspaceStore((s) => s.activeModule);
  const mobileView = useWorkspaceStore((s) => s.mobileView);

  const { sendTyping, ackMessageRead } = useRealtimeSocket(Boolean(user));
  const notificationsQuery = useNotificationsFeed(Boolean(user));

  useEffect(() => {
    if (authChecked && !user) {
      router.replace("/login");
    }
  }, [authChecked, router, user]);

  if (!authChecked || !user) {
    return (
      <div className="flex min-h-dvh items-center justify-center bg-canvas">
        <div className="flex items-center gap-2.5 text-xs font-medium text-muted">
          <Loader2 className="h-4 w-4 animate-spin text-brand" />
          <span>Loading Sagittariuz Connect workspace...</span>
        </div>
      </div>
    );
  }

  const isThreePanelMessaging =
    activeModule === "chats" ||
    activeModule === "groups" ||
    activeModule === "channels";

  const convMode =
    activeModule === "groups"
      ? "group"
      : activeModule === "channels"
      ? "channel"
      : "direct";

  return (
    <div className="flex h-dvh w-full overflow-hidden bg-canvas">
      <LeftSidebar
        unreadNotificationsCount={notificationsQuery.data?.unread_count ?? 0}
      />

      {isThreePanelMessaging ? (
        <main className="flex flex-1 overflow-hidden">
          <div
            className={cn(
              "h-full w-full md:w-auto",
              mobileView === "detail" ? "hidden md:block" : "block"
            )}
          >
            <ConversationListPanel mode={convMode} />
          </div>
          <div
            className={cn(
              "h-full flex-1",
              mobileView === "list" ? "hidden md:flex" : "flex"
            )}
          >
            <ChatThreadPanel
              sendTyping={sendTyping}
              ackMessageRead={ackMessageRead}
            />
          </div>
        </main>
      ) : null}

      {activeModule === "stories" ? <StoriesModule /> : null}
      {activeModule === "calls" ? <CallsModule /> : null}
      {activeModule === "meetings" ? <MeetingsModule /> : null}
      {activeModule === "files" ? <FilesModule /> : null}
      {activeModule === "pocket" ? <PocketModule /> : null}
      {activeModule === "directory" ? <DirectoryModule /> : null}
      {activeModule === "settings" ? <SettingsModule /> : null}
      {activeModule === "admin" ? <AdminDashboardModule /> : null}

      <GlobalSearchModal />
      <NotificationsModal
        notifications={notificationsQuery.data?.items ?? []}
        unreadCount={notificationsQuery.data?.unread_count ?? 0}
      />
      <LiveKitCallOverlay />
    </div>
  );
}
