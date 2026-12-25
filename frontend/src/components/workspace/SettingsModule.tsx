"use client";

import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Bell,
  KeyRound,
  Laptop,
  Lock,
  Monitor,
  Moon,
  Shield,
  Sun,
  UserCheck,
} from "lucide-react";
import { Badge, Button, Input, UserAvatar } from "@/components/ui/Primitives";
import { ApiError, apiFetch } from "@/lib/api";
import { formatRelativeTime } from "@/lib/utils";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";
import type { AuthUser, ColorSchemePreference } from "@/types/models";

interface ActiveSessionItem {
  id: string;
  device_id: string | null;
  ip_address: string | null;
  user_agent: string | null;
  last_active_at: string;
  expires_at: string;
  is_current: boolean;
}

interface DeviceItem {
  id: string;
  device_name: string;
  user_agent: string | null;
  ip_address: string | null;
  last_seen_at: string;
  is_current: boolean;
  has_push_subscription: boolean;
}

export function SettingsModule() {
  const queryClient = useQueryClient();
  const user = useWorkspaceStore((s) => s.user);
  const setUser = useWorkspaceStore((s) => s.setUser);
  const colorScheme = useWorkspaceStore((s) => s.colorScheme);
  const setColorScheme = useWorkspaceStore((s) => s.setColorScheme);

  const [fullName, setFullName] = useState(user?.profile?.full_name ?? "");
  const [designation, setDesignation] = useState(
    user?.profile?.designation ?? ""
  );
  const [contactNumber, setContactNumber] = useState(
    user?.profile?.contact_number ?? ""
  );
  const [statusText, setStatusText] = useState(
    user?.profile?.status_text ?? ""
  );
  const [availability, setAvailability] = useState(
    user?.profile?.availability_status ?? "available"
  );
  const [office, setOffice] = useState(user?.profile?.location_office ?? "");
  const [avatarUrl, setAvatarUrl] = useState(user?.profile?.avatar_url ?? "");

  const [mfaSetupData, setMfaSetupData] = useState<{
    secret: string;
    otpauth_uri: string;
  } | null>(null);
  const [mfaCode, setMfaCode] = useState("");
  const [feedback, setFeedback] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const sessionsQuery = useQuery({
    queryKey: ["auth-sessions"],
    queryFn: () => apiFetch<ActiveSessionItem[]>("/api/auth/sessions"),
  });

  const devicesQuery = useQuery({
    queryKey: ["auth-devices"],
    queryFn: () => apiFetch<DeviceItem[]>("/api/auth/devices"),
  });

  const refreshMe = async () => {
    const me = await apiFetch<AuthUser>("/api/auth/me");
    setUser(me);
  };

  const profileMutation = useMutation({
    mutationFn: () =>
      apiFetch("/api/users/me/profile", {
        method: "PATCH",
        body: JSON.stringify({
          full_name: fullName,
          designation,
          contact_number: contactNumber,
          status_text: statusText,
          availability_status: availability,
          location_office: office,
          avatar_url: avatarUrl || null,
        }),
      }),
    onSuccess: async () => {
      await refreshMe();
      setFeedback("Profile and availability updated.");
      setError(null);
    },
    onError: (err) =>
      setError(err instanceof ApiError ? err.detail : "Update failed."),
  });

  const togglePrivacy = async (key: string, value: boolean | string) => {
    try {
      await apiFetch("/api/users/me/privacy", {
        method: "PATCH",
        body: JSON.stringify({ [key]: value }),
      });
      await refreshMe();
      setFeedback("Privacy controls saved.");
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to save privacy.");
    }
  };

  const toggleNotificationPref = async (key: string, value: boolean) => {
    try {
      await apiFetch("/api/users/me/notifications", {
        method: "PATCH",
        body: JSON.stringify({ [key]: value }),
      });
      await refreshMe();
      setFeedback("Notification preferences updated.");
    } catch (err) {
      setError(
        err instanceof ApiError ? err.detail : "Failed to update notifications."
      );
    }
  };

  const startMfaSetup = async () => {
    try {
      const data = await apiFetch<{ secret: string; otpauth_uri: string }>(
        "/api/auth/mfa/setup",
        { method: "POST" }
      );
      setMfaSetupData(data);
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "MFA setup failed.");
    }
  };

  const confirmEnableMfa = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await apiFetch("/api/auth/mfa/enable", {
        method: "POST",
        body: JSON.stringify({ code: mfaCode }),
      });
      setMfaSetupData(null);
      setMfaCode("");
      await refreshMe();
      setFeedback("Multi-factor authentication enabled.");
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Invalid code.");
    }
  };

  const disableMfa = async () => {
    if (!mfaCode) {
      setError("Enter your current 6-digit authenticator code to disable MFA.");
      return;
    }
    try {
      await apiFetch("/api/auth/mfa/disable", {
        method: "POST",
        body: JSON.stringify({ code: mfaCode }),
      });
      setMfaCode("");
      await refreshMe();
      setFeedback("Multi-factor authentication disabled.");
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Invalid code.");
    }
  };

  const revokeSession = async (id: string) => {
    await apiFetch(`/api/auth/sessions/${id}`, { method: "DELETE" });
    await queryClient.invalidateQueries({ queryKey: ["auth-sessions"] });
  };

  const revokeOtherSessions = async () => {
    await apiFetch("/api/auth/sessions/revoke-others", { method: "POST" });
    await queryClient.invalidateQueries({ queryKey: ["auth-sessions"] });
    setFeedback("All other sessions signed out.");
  };

  const revokeDevice = async (id: string) => {
    await apiFetch(`/api/auth/devices/${id}`, { method: "DELETE" });
    await queryClient.invalidateQueries({ queryKey: ["auth-devices"] });
    await queryClient.invalidateQueries({ queryKey: ["auth-sessions"] });
  };

  return (
    <div className="flex-1 overflow-y-auto bg-canvas p-6 pb-20 md:pb-8">
      <div className="mx-auto max-w-4xl space-y-6">
        <header className="flex flex-wrap items-center justify-between gap-4 border-b border-line pb-4">
          <div>
            <h1 className="text-lg font-semibold text-ink">
              Account, Privacy & Security Settings
            </h1>
            <p className="text-xs text-muted">
              Manage your Sagittariuz profile, theme preference, privacy, notifications, MFA, and devices.
            </p>
          </div>
          <div className="flex items-center gap-2">
            {user?.roles.map((role) => (
              <Badge key={role} tone="brand">
                {role.replace("_", " ").toUpperCase()}
              </Badge>
            ))}
          </div>
        </header>

        {feedback ? (
          <div className="rounded-lg border border-success/30 bg-success/10 px-4 py-2.5 text-xs font-medium text-success">
            {feedback}
          </div>
        ) : null}
        {error ? (
          <div className="rounded-lg border border-danger/30 bg-danger/10 px-4 py-2.5 text-xs font-medium text-danger">
            {error}
          </div>
        ) : null}

        {/* Profile & Availability */}
        <section className="rounded-xl border border-line bg-surface p-5">
          <div className="mb-4 flex items-center gap-3">
            <UserCheck className="h-4 w-4 text-brand" />
            <h2 className="text-sm font-semibold text-ink">
              Employee Profile & Status
            </h2>
          </div>

          <div className="mb-5 flex items-center gap-4">
            <UserAvatar
              name={fullName || user?.email || "Employee"}
              avatarUrl={avatarUrl || null}
              isOnline
              size="lg"
            />
            <div>
              <div className="text-sm font-semibold text-ink">
                {user?.profile?.full_name} ({user?.profile?.employee_code})
              </div>
              <div className="text-xs text-muted">
                {user?.email} · {user?.profile?.department_name ?? "Sagittariuz"}
              </div>
            </div>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label
                htmlFor="settings-fullname"
                className="mb-1 block text-xs font-medium text-ink"
              >
                Full name
              </label>
              <Input
                id="settings-fullname"
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
              />
            </div>
            <div>
              <label
                htmlFor="settings-designation"
                className="mb-1 block text-xs font-medium text-ink"
              >
                Designation
              </label>
              <Input
                id="settings-designation"
                value={designation}
                onChange={(e) => setDesignation(e.target.value)}
              />
            </div>
            <div>
              <label
                htmlFor="settings-availability"
                className="mb-1 block text-xs font-medium text-ink"
              >
                Availability
              </label>
              <select
                id="settings-availability"
                value={availability}
                onChange={(e) => setAvailability(e.target.value)}
                className="h-10 w-full rounded-lg border border-line-strong bg-surface px-3 text-sm text-ink"
              >
                <option value="available">Available</option>
                <option value="busy">Busy</option>
                <option value="in_meeting">In a Meeting</option>
                <option value="away">Away</option>
              </select>
            </div>
            <div>
              <label
                htmlFor="settings-status-text"
                className="mb-1 block text-xs font-medium text-ink"
              >
                Custom status note
              </label>
              <Input
                id="settings-status-text"
                placeholder="Working on Q1 rollout..."
                value={statusText}
                onChange={(e) => setStatusText(e.target.value)}
              />
            </div>
            <div>
              <label
                htmlFor="settings-phone"
                className="mb-1 block text-xs font-medium text-ink"
              >
                Contact number
              </label>
              <Input
                id="settings-phone"
                type="tel"
                value={contactNumber}
                onChange={(e) => setContactNumber(e.target.value)}
              />
            </div>
            <div>
              <label
                htmlFor="settings-office"
                className="mb-1 block text-xs font-medium text-ink"
              >
                Office location
              </label>
              <Input
                id="settings-office"
                value={office}
                onChange={(e) => setOffice(e.target.value)}
              />
            </div>
          </div>

          <div className="mt-4 flex justify-end">
            <Button
              onClick={() => profileMutation.mutate()}
              loading={profileMutation.isPending}
            >
              Save Profile
            </Button>
          </div>
        </section>

        {/* Three-state Color Scheme Control (Modern Web Guidance dark-mode-toggle) */}
        <section className="rounded-xl border border-line bg-surface p-5">
          <div className="mb-3 flex items-center gap-3">
            <Monitor className="h-4 w-4 text-brand" />
            <h2 className="text-sm font-semibold text-ink">
              Appearance & Theme
            </h2>
          </div>
          <p className="mb-4 text-xs text-muted">
            Follow your operating system theme automatically or pin Light or Dark mode.
          </p>
          <div className="grid grid-cols-3 gap-3">
            {(
              [
                { id: "system", label: "System Default", icon: Monitor },
                { id: "light", label: "Light Mode", icon: Sun },
                { id: "dark", label: "Dark Navy", icon: Moon },
              ] as Array<{
                id: ColorSchemePreference;
                label: string;
                icon: React.ComponentType<{ className?: string }>;
              }>
            ).map((opt) => {
              const Icon = opt.icon;
              const selected = colorScheme === opt.id;
              return (
                <button
                  key={opt.id}
                  id={`theme-${opt.id}`}
                  type="button"
                  onClick={() => setColorScheme(opt.id)}
                  className={`flex items-center justify-center gap-2 rounded-xl border px-3 py-3 text-xs font-medium transition ${
                    selected
                      ? "border-brand bg-brand/10 text-brand"
                      : "border-line bg-elevated/50 text-ink hover:bg-elevated"
                  }`}
                >
                  <Icon className="h-4 w-4" />
                  <span>{opt.label}</span>
                </button>
              );
            })}
          </div>
        </section>

        {/* Privacy & Notification Preferences */}
        <div className="grid gap-6 md:grid-cols-2">
          <section className="rounded-xl border border-line bg-surface p-5">
            <div className="mb-3 flex items-center gap-2.5">
              <Lock className="h-4 w-4 text-brand" />
              <h2 className="text-sm font-semibold text-ink">
                Privacy Controls
              </h2>
            </div>
            <div className="space-y-3 text-xs">
              {[
                {
                  key: "show_contact_number",
                  label: "Display phone number in Employee Directory",
                },
                {
                  key: "show_read_receipts",
                  label: "Send read receipts in direct conversations",
                },
                {
                  key: "show_online_status",
                  label: "Share live online presence indicator",
                },
                {
                  key: "allow_direct_calls",
                  label: "Allow direct 1:1 incoming voice & video calls",
                },
              ].map((item) => {
                const checked = Boolean(
                  (user?.privacy_settings as Record<string, unknown>)?.[item.key]
                );
                return (
                  <label
                    key={item.key}
                    className="flex cursor-pointer items-center justify-between rounded-lg border border-line px-3 py-2.5"
                  >
                    <span className="text-ink">{item.label}</span>
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={(e) =>
                        togglePrivacy(item.key, e.target.checked)
                      }
                      className="h-4 w-4 rounded"
                    />
                  </label>
                );
              })}
            </div>
          </section>

          <section className="rounded-xl border border-line bg-surface p-5">
            <div className="mb-3 flex items-center gap-2.5">
              <Bell className="h-4 w-4 text-brand" />
              <h2 className="text-sm font-semibold text-ink">
                Notifications & Do Not Disturb
              </h2>
            </div>
            <div className="space-y-3 text-xs">
              <label className="flex cursor-pointer items-center justify-between rounded-lg border border-warning/30 bg-warning/10 px-3 py-2.5">
                <span className="font-semibold text-ink">
                  Do Not Disturb (pause alerts)
                </span>
                <input
                  type="checkbox"
                  checked={Boolean(user?.dnd_enabled)}
                  onChange={(e) =>
                    toggleNotificationPref("dnd_enabled", e.target.checked)
                  }
                  className="h-4 w-4 rounded"
                />
              </label>

              {[
                { key: "direct_messages", label: "Direct messages & replies" },
                { key: "group_messages", label: "Group messages & mentions" },
                { key: "announcements", label: "Company & HR announcements" },
                { key: "meetings", label: "Meeting invites & reminders" },
              ].map((item) => {
                const checked =
                  user?.notification_preferences?.[item.key] !== false;
                return (
                  <label
                    key={item.key}
                    className="flex cursor-pointer items-center justify-between rounded-lg border border-line px-3 py-2.5"
                  >
                    <span className="text-ink">{item.label}</span>
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={(e) =>
                        toggleNotificationPref(item.key, e.target.checked)
                      }
                      className="h-4 w-4 rounded"
                    />
                  </label>
                );
              })}
            </div>
          </section>
        </div>

        {/* Multi-Factor Authentication */}
        <section className="rounded-xl border border-line bg-surface p-5">
          <div className="mb-3 flex items-center justify-between">
            <div className="flex items-center gap-2.5">
              <KeyRound className="h-4 w-4 text-brand" />
              <h2 className="text-sm font-semibold text-ink">
                Multi-Factor Authentication (TOTP)
              </h2>
            </div>
            <Badge tone={user?.mfa_enabled ? "success" : "neutral"}>
              {user?.mfa_enabled ? "Enabled" : "Not Enabled"}
            </Badge>
          </div>

          {!user?.mfa_enabled ? (
            mfaSetupData ? (
              <form onSubmit={confirmEnableMfa} className="space-y-3">
                <div className="rounded-lg bg-elevated p-3 text-xs">
                  <div className="font-medium text-ink">
                    Authenticator Secret Key:
                  </div>
                  <code className="mt-1 block font-mono text-brand select-all">
                    {mfaSetupData.secret}
                  </code>
                </div>
                <div className="flex gap-2">
                  <Input
                    placeholder="Enter 6-digit code"
                    inputMode="numeric"
                    value={mfaCode}
                    onChange={(e) => setMfaCode(e.target.value)}
                    required
                  />
                  <Button type="submit">Verify & Enable</Button>
                </div>
              </form>
            ) : (
              <Button variant="outline" size="sm" onClick={startMfaSetup}>
                Configure Authenticator App
              </Button>
            )
          ) : (
            <div className="flex flex-wrap items-center gap-2">
              <Input
                placeholder="6-digit code to disable"
                value={mfaCode}
                onChange={(e) => setMfaCode(e.target.value)}
                className="max-w-xs"
              />
              <Button variant="danger" size="sm" onClick={disableMfa}>
                Disable MFA
              </Button>
            </div>
          )}
        </section>

        {/* Active Sessions & Devices */}
        <div className="grid gap-6 md:grid-cols-2">
          <section className="rounded-xl border border-line bg-surface p-5">
            <div className="mb-3 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Shield className="h-4 w-4 text-brand" />
                <h2 className="text-sm font-semibold text-ink">
                  Active Sessions
                </h2>
              </div>
              <Button
                variant="outline"
                size="sm"
                onClick={revokeOtherSessions}
              >
                Revoke Others
              </Button>
            </div>
            <div className="space-y-2.5">
              {(sessionsQuery.data ?? []).map((s) => (
                <div
                  key={s.id}
                  className="flex items-center justify-between rounded-lg border border-line p-3 text-xs"
                >
                  <div className="min-w-0">
                    <div className="truncate font-medium text-ink">
                      {s.ip_address ?? "Internal Network"}{" "}
                      {s.is_current ? (
                        <Badge tone="success" className="ml-1">
                          Current
                        </Badge>
                      ) : null}
                    </div>
                    <div className="truncate text-[11px] text-muted">
                      Active {formatRelativeTime(s.last_active_at)}
                    </div>
                  </div>
                  {!s.is_current ? (
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => revokeSession(s.id)}
                    >
                      Revoke
                    </Button>
                  ) : null}
                </div>
              ))}
            </div>
          </section>

          <section className="rounded-xl border border-line bg-surface p-5">
            <div className="mb-3 flex items-center gap-2">
              <Laptop className="h-4 w-4 text-brand" />
              <h2 className="text-sm font-semibold text-ink">
                Trusted Devices
              </h2>
            </div>
            <div className="space-y-2.5">
              {(devicesQuery.data ?? []).map((d) => (
                <div
                  key={d.id}
                  className="flex items-center justify-between rounded-lg border border-line p-3 text-xs"
                >
                  <div className="min-w-0">
                    <div className="truncate font-medium text-ink">
                      {d.device_name}{" "}
                      {d.is_current ? (
                        <Badge tone="brand" className="ml-1">
                          This Device
                        </Badge>
                      ) : null}
                    </div>
                    <div className="truncate text-[11px] text-muted">
                      Seen {formatRelativeTime(d.last_seen_at)}
                    </div>
                  </div>
                  {!d.is_current ? (
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => revokeDevice(d.id)}
                    >
                      Sign Out
                    </Button>
                  ) : null}
                </div>
              ))}
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
