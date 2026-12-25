"use client";

import React, { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Eye, EyeOff, Lock, Mail, ShieldCheck } from "lucide-react";
import { SagittariuzLogo } from "@/components/brand/SagittariuzLogo";
import { Button, Input } from "@/components/ui/Primitives";
import { ApiError, apiFetch } from "@/lib/api";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";
import type { AuthUser } from "@/types/models";

interface LoginApiResult {
  mfa_required: boolean;
  csrf_token?: string;
  message?: string;
  user?: AuthUser;
}

export default function LoginPage() {
  const router = useRouter();
  const setUser = useWorkspaceStore((s) => s.setUser);
  const setAuthChecked = useWorkspaceStore((s) => s.setAuthChecked);

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [mfaRequired, setMfaRequired] = useState(false);
  const [mfaCode, setMfaCode] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const res = await apiFetch<LoginApiResult>("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({
          email,
          password,
          mfa_code: mfaRequired ? mfaCode : undefined,
          device_name:
            typeof navigator !== "undefined"
              ? navigator.platform || "Enterprise Browser"
              : "Web Browser",
        }),
      });
      if (res.mfa_required) {
        setMfaRequired(true);
        setLoading(false);
        return;
      }
      if (res.user) {
        setUser(res.user);
        setAuthChecked(true);
        router.push("/");
      }
    } catch (err) {
      setError(
        err instanceof ApiError ? err.detail : "Unable to sign in right now."
      );
    } finally {
      setLoading(false);
    }
  };

  return (
    <main className="flex min-h-dvh flex-col justify-center bg-canvas px-4 py-10">
      <div className="mx-auto w-full max-w-md rounded-2xl border border-line bg-surface p-7 shadow-lg">
        <div className="mb-6 flex items-center justify-between">
          <SagittariuzLogo />
          <span className="rounded-md bg-elevated px-2.5 py-1 text-[11px] font-medium text-muted">
            Internal SSO & RBAC
          </span>
        </div>

        <h1 className="text-xl font-semibold tracking-tight text-ink">
          Sign in to Sagittariuz Connect
        </h1>
        <p className="mt-1 text-xs text-muted">
          Authorized company workspace for messaging, channels, calls, and meetings.
        </p>

        {error ? (
          <div
            role="alert"
            id="login-error-banner"
            className="mt-4 rounded-lg border border-danger/30 bg-danger/10 px-3.5 py-2.5 text-xs font-medium text-danger"
          >
            {error}
          </div>
        ) : null}

        <form
          id="login-form"
          onSubmit={handleSubmit}
          className="mt-5 space-y-4"
        >
          <div>
            <label
              htmlFor="login-email"
              className="mb-1.5 block text-xs font-medium text-ink"
            >
              Company email
            </label>
            <div className="relative">
              <Mail className="pointer-events-none absolute top-3 left-3 h-4 w-4 text-muted" />
              <Input
                id="login-email"
                name="email"
                type="email"
                autoComplete="username"
                spellCheck={false}
                enterKeyHint="next"
                required
                placeholder="name@sagittariuz.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className="pl-9"
              />
            </div>
          </div>

          <div>
            <div className="mb-1.5 flex items-center justify-between">
              <label
                htmlFor="current-password"
                className="block text-xs font-medium text-ink"
              >
                Password
              </label>
              <Link
                href="/forgot-password"
                id="forgot-password-link"
                className="text-xs font-medium text-brand hover:underline"
              >
                Forgot password?
              </Link>
            </div>
            <div className="relative">
              <Lock className="pointer-events-none absolute top-3 left-3 h-4 w-4 text-muted" />
              <Input
                id="current-password"
                name="password"
                type={showPassword ? "text" : "password"}
                autoComplete="current-password"
                enterKeyHint={mfaRequired ? "next" : "done"}
                required
                minLength={8}
                placeholder="Enter your password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="pr-10 pl-9"
              />
              <button
                type="button"
                id="toggle-password-visibility"
                onClick={() => setShowPassword((prev) => !prev)}
                aria-label={showPassword ? "Hide password" : "Show password"}
                className="absolute top-2.5 right-2.5 rounded-md p-1 text-muted hover:bg-elevated hover:text-ink"
              >
                {showPassword ? (
                  <EyeOff className="h-4 w-4" />
                ) : (
                  <Eye className="h-4 w-4" />
                )}
              </button>
            </div>
          </div>

          {mfaRequired ? (
            <div>
              <label
                htmlFor="mfa-code"
                className="mb-1.5 block text-xs font-medium text-ink"
              >
                6-digit authenticator code
              </label>
              <div className="relative">
                <ShieldCheck className="pointer-events-none absolute top-3 left-3 h-4 w-4 text-brand" />
                <Input
                  id="mfa-code"
                  name="mfa_code"
                  type="text"
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  enterKeyHint="done"
                  required
                  placeholder="123456"
                  value={mfaCode}
                  onChange={(e) => setMfaCode(e.target.value)}
                  className="pl-9 font-mono tracking-widest"
                />
              </div>
            </div>
          ) : null}

          <Button
            id="sign-in-submit"
            type="submit"
            size="lg"
            loading={loading}
            className="w-full"
          >
            Sign In
          </Button>
        </form>

        <div className="mt-6 border-t border-line pt-4 text-center text-xs text-muted">
          New Sagittariuz employee?{" "}
          <Link
            href="/register"
            id="go-to-register-link"
            className="font-semibold text-brand hover:underline"
          >
            Complete employee onboarding
          </Link>
        </div>
      </div>
    </main>
  );
}
