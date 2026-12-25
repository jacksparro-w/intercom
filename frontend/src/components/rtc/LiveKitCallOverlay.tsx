"use client";

import React, { useEffect, useRef, useState } from "react";
import {
  LiveKitRoom,
  RoomAudioRenderer,
  VideoTrack,
  isTrackReference,
  useConnectionState,
  useLocalParticipant,
  useParticipants,
  useTracks,
} from "@livekit/components-react";
import { Track } from "livekit-client";
import {
  Camera,
  CameraOff,
  Maximize2,
  Mic,
  MicOff,
  MonitorUp,
  PhoneCall,
  PhoneOff,
  PictureInPicture2,
  RefreshCw,
} from "lucide-react";
import { Badge, Button, UserAvatar } from "@/components/ui/Primitives";
import { apiFetch } from "@/lib/api";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";

function formatDuration(sec: number): string {
  const m = Math.floor(sec / 60)
    .toString()
    .padStart(2, "0");
  const s = (sec % 60).toString().padStart(2, "0");
  return `${m}:${s}`;
}

function LiveKitStageControls({
  title,
  initialVideo,
  onHangup,
}: {
  title: string;
  initialVideo: boolean;
  onHangup: () => void;
}) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const connectionState = useConnectionState();
  const participants = useParticipants();
  const {
    localParticipant,
    isMicrophoneEnabled,
    isCameraEnabled,
    isScreenShareEnabled,
  } = useLocalParticipant();

  const tracks = useTracks(
    [
      { source: Track.Source.Camera, withPlaceholder: false },
      { source: Track.Source.ScreenShare, withPlaceholder: false },
    ],
    { onlySubscribed: false }
  );

  const [elapsed, setElapsed] = useState(0);
  const [videoDevices, setVideoDevices] = useState<MediaDeviceInfo[]>([]);
  const [activeDeviceIdx, setActiveDeviceIdx] = useState(0);

  useEffect(() => {
    const t = setInterval(() => setElapsed((s) => s + 1), 1000);
    return () => clearInterval(t);
  }, []);

  useEffect(() => {
    if (typeof navigator !== "undefined" && navigator.mediaDevices?.enumerateDevices) {
      navigator.mediaDevices
        .enumerateDevices()
        .then((list) =>
          setVideoDevices(list.filter((d) => d.kind === "videoinput"))
        )
        .catch(() => {});
    }
  }, [initialVideo]);

  const switchCameraDevice = async () => {
    if (videoDevices.length < 2) return;
    const nextIdx = (activeDeviceIdx + 1) % videoDevices.length;
    setActiveDeviceIdx(nextIdx);
    const nextDevice = videoDevices[nextIdx];
    if (nextDevice) {
      await localParticipant.setCameraEnabled(true, {
        deviceId: nextDevice.deviceId,
      });
    }
  };

  const toggleFullscreen = async () => {
    if (!containerRef.current) return;
    if (document.fullscreenElement) {
      await document.exitFullscreen();
    } else {
      await containerRef.current.requestFullscreen();
    }
  };

  const togglePiP = async () => {
    const firstVideo = containerRef.current?.querySelector("video");
    if (!firstVideo) return;
    if (document.pictureInPictureElement) {
      await document.exitPictureInPicture();
    } else if ("requestPictureInPicture" in firstVideo) {
      await firstVideo.requestPictureInPicture();
    }
  };

  return (
    <div
      ref={containerRef}
      className="fixed inset-x-4 bottom-4 z-40 mx-auto flex max-w-4xl flex-col overflow-hidden rounded-2xl border border-slate-700 bg-[#0B1220] text-slate-100 shadow-2xl md:inset-x-auto md:right-6 md:w-[640px]"
    >
      {/* Stage Top Bar */}
      <div className="flex items-center justify-between border-b border-slate-800 px-4 py-2.5">
        <div className="flex items-center gap-2.5">
          <span className="h-2.5 w-2.5 animate-pulse rounded-full bg-success" />
          <span className="text-xs font-semibold">{title}</span>
          <Badge tone="brand">{formatDuration(elapsed)}</Badge>
        </div>
        <div className="flex items-center gap-2 text-[11px] text-slate-400">
          <span>
            {participants.length}{" "}
            {participants.length === 1 ? "participant" : "participants"}
          </span>
          <span>·</span>
          <span className="capitalize">{String(connectionState)}</span>
        </div>
      </div>

      {/* Participant & Screen-Share Grid with Active Speaker Highlight */}
      <div className="grid max-h-80 min-h-48 grid-cols-2 gap-2.5 overflow-y-auto p-3">
        {tracks.filter(isTrackReference).map((trackRef) => (
          <div
            key={`${trackRef.participant.identity}-${trackRef.source}`}
            className={`relative overflow-hidden rounded-xl border bg-slate-900 ${
              trackRef.participant.isSpeaking
                ? "border-success ring-2 ring-success/40"
                : "border-slate-800"
            }`}
          >
            <VideoTrack
              trackRef={trackRef}
              className="aspect-video h-full w-full object-cover"
            />
            <div className="absolute bottom-1.5 left-2 rounded bg-black/65 px-2 py-0.5 text-[10px] font-medium">
              {trackRef.participant.name || trackRef.participant.identity}
              {trackRef.source === Track.Source.ScreenShare ? " (Screen)" : ""}
            </div>
          </div>
        ))}

        {participants
          .filter(
            (p) =>
              !tracks.some(
                (t) =>
                  t.participant.identity === p.identity &&
                  t.source === Track.Source.Camera
              )
          )
          .map((p) => (
            <div
              key={p.identity}
              className={`flex aspect-video flex-col items-center justify-center rounded-xl border bg-slate-900/90 p-3 ${
                p.isSpeaking
                  ? "border-success ring-2 ring-success/40"
                  : "border-slate-800"
              }`}
            >
              <UserAvatar name={p.name || "Colleague"} size="md" />
              <span className="mt-2 truncate text-xs font-medium">
                {p.name || "Participant"}
              </span>
              <span className="text-[10px] text-slate-400">
                {p.isSpeaking
                  ? "Speaking..."
                  : p.isMicrophoneEnabled
                  ? "Audio connected"
                  : "Muted"}
              </span>
            </div>
          ))}
      </div>

      {/* Media Controls Footer */}
      <div className="flex flex-wrap items-center justify-center gap-2 border-t border-slate-800 bg-slate-950/70 px-4 py-3">
        <Button
          size="sm"
          variant={isMicrophoneEnabled ? "secondary" : "danger"}
          onClick={() =>
            void localParticipant.setMicrophoneEnabled(!isMicrophoneEnabled)
          }
        >
          {isMicrophoneEnabled ? (
            <Mic className="h-4 w-4" />
          ) : (
            <MicOff className="h-4 w-4" />
          )}
          <span>{isMicrophoneEnabled ? "Mute" : "Unmute"}</span>
        </Button>

        <Button
          size="sm"
          variant={isCameraEnabled ? "secondary" : "outline"}
          onClick={() =>
            void localParticipant.setCameraEnabled(!isCameraEnabled)
          }
        >
          {isCameraEnabled ? (
            <Camera className="h-4 w-4" />
          ) : (
            <CameraOff className="h-4 w-4" />
          )}
          <span>{isCameraEnabled ? "Camera On" : "Camera Off"}</span>
        </Button>

        {videoDevices.length > 1 ? (
          <Button
            size="sm"
            variant="ghost"
            title="Switch camera"
            onClick={() => void switchCameraDevice()}
          >
            <RefreshCw className="h-4 w-4" />
          </Button>
        ) : null}

        <Button
          size="sm"
          variant={isScreenShareEnabled ? "primary" : "outline"}
          onClick={() =>
            void localParticipant.setScreenShareEnabled(!isScreenShareEnabled)
          }
        >
          <MonitorUp className="h-4 w-4" />
          <span>{isScreenShareEnabled ? "Stop Share" : "Share Screen"}</span>
        </Button>

        <Button
          size="sm"
          variant="ghost"
          title="Picture in Picture"
          onClick={() => void togglePiP()}
        >
          <PictureInPicture2 className="h-4 w-4" />
        </Button>

        <Button
          size="sm"
          variant="ghost"
          title="Full screen"
          onClick={() => void toggleFullscreen()}
        >
          <Maximize2 className="h-4 w-4" />
        </Button>

        <Button size="sm" variant="danger" onClick={onHangup}>
          <PhoneOff className="h-4 w-4" />
          <span>Leave</span>
        </Button>
      </div>
    </div>
  );
}

export function LiveKitCallOverlay() {
  const activeCall = useWorkspaceStore((s) => s.activeCall);
  const incomingCall = useWorkspaceStore((s) => s.incomingCall);
  const setActiveCall = useWorkspaceStore((s) => s.setActiveCall);
  const setIncomingCall = useWorkspaceStore((s) => s.setIncomingCall);

  const acceptIncoming = async () => {
    if (!incomingCall) return;
    try {
      const res = await apiFetch<{
        call: { id: string; livekit_room: string };
        token: string;
        livekit_ws_url: string;
      }>(`/api/calls/${incomingCall.callId}/accept`, { method: "POST" });
      setActiveCall({
        callId: res.call.id,
        title: `Call with ${incomingCall.initiatorName}`,
        roomName: res.call.livekit_room,
        token: res.token,
        livekitUrl: res.livekit_ws_url,
        callType: incomingCall.callType,
        isMeeting: false,
      });
    } finally {
      setIncomingCall(null);
    }
  };

  const rejectIncoming = async () => {
    if (!incomingCall) return;
    try {
      await apiFetch(`/api/calls/${incomingCall.callId}/reject`, {
        method: "POST",
      });
    } finally {
      setIncomingCall(null);
    }
  };

  const hangupActive = async () => {
    if (activeCall?.callId) {
      await apiFetch(`/api/calls/${activeCall.callId}/end`, {
        method: "POST",
      }).catch(() => {});
    }
    setActiveCall(null);
  };

  return (
    <>
      {/* Incoming Call Notification Banner */}
      {incomingCall ? (
        <div
          role="alertdialog"
          aria-label="Incoming call"
          className="fixed top-4 right-4 z-50 flex w-88 items-center justify-between gap-3 rounded-2xl border border-brand bg-[#0B1220] p-4 text-slate-100 shadow-2xl"
        >
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 animate-bounce items-center justify-center rounded-full bg-brand text-white">
              <PhoneCall className="h-5 w-5" />
            </div>
            <div>
              <div className="text-xs font-semibold">
                {incomingCall.initiatorName}
              </div>
              <div className="text-[11px] text-slate-400">
                Incoming {incomingCall.callType} call...
              </div>
            </div>
          </div>
          <div className="flex gap-1.5">
            <Button size="sm" onClick={() => void acceptIncoming()}>
              Accept
            </Button>
            <Button
              size="sm"
              variant="danger"
              onClick={() => void rejectIncoming()}
            >
              Decline
            </Button>
          </div>
        </div>
      ) : null}

      {/* Active LiveKit WebRTC Session */}
      {activeCall ? (
        <LiveKitRoom
          serverUrl={activeCall.livekitUrl}
          token={activeCall.token}
          connect={true}
          audio={true}
          video={activeCall.callType === "video"}
          onDisconnected={() => setActiveCall(null)}
        >
          <RoomAudioRenderer />
          <LiveKitStageControls
            title={activeCall.title}
            initialVideo={activeCall.callType === "video"}
            onHangup={() => void hangupActive()}
          />
        </LiveKitRoom>
      ) : null}
    </>
  );
}
