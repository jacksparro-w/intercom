"use client";

import React, { useState } from "react";
import Link from "next/link";
import { SagittariuzLogo } from "@/components/brand/SagittariuzLogo";
import { Button, Input } from "@/components/ui/Primitives";
import { ApiError, apiFetch } from "@/lib/api";

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [resetToken, setResetToken] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [step, setStep] = useState<"request" | "reset" | "done">("request");
  const [infoMessage, setInfoMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const handleRequestReset = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const res = await apiFetch<{ message: string; reset_token_dev?: string }>(
        "/api/auth/forgot-password",
        {
          method: "POST",
          body: JSON.stringify({ email }),
        }
      );
      setInfoMessage(res.message);
      if (res.reset_token_dev) {
        setResetToken(res.reset_token_dev);
      }
      setStep("reset");
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Request failed.");
    } finally {
      setLoading(false);
    }
  };

  const handleResetPassword = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      await apiFetch("/api/auth/reset-password", {
        method: "POST",
        body: JSON.stringify({ token: resetToken, new_password: newPassword }),
      });
      setStep("done");
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Reset failed.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <main className="flex min-h-dvh flex-col justify-center bg-canvas px-4 py-10">
      <div className="mx-auto w-full max-w-md rounded-2xl border border-line bg-surface p-7 shadow-lg">
        <SagittariuzLogo className="mb-5" />
        <h1 className="text-xl font-semibold text-ink">Reset your password</h1>
        <p className="mt-1 text-xs text-muted">
          Resetting your password revokes all active sessions across devices.
        </p>

        {error ? (
          <div
            role="alert"
            className="mt-4 rounded-lg border border-danger/30 bg-danger/10 px-3.5 py-2.5 text-xs text-danger"
          >
            {error}
          </div>
        ) : null}

        {infoMessage && step === "reset" ? (
          <div className="mt-4 rounded-lg border border-brand/30 bg-brand/10 px-3.5 py-2.5 text-xs text-ink">
            {infoMessage}
          </div>
        ) : null}

        {step === "request" ? (
          <form onSubmit={handleRequestReset} className="mt-5 space-y-4">
            <div>
              <label
                htmlFor="forgot-email"
                className="mb-1 block text-xs font-medium text-ink"
              >
                Company email
              </label>
              <Input
                id="forgot-email"
                name="email"
                type="email"
                autoComplete="username"
                spellCheck={false}
                required
                placeholder="name@sagittariuz.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
            </div>
            <Button type="submit" size="lg" loading={loading} className="w-full">
              Request Password Reset
            </Button>
          </form>
        ) : null}

        {step === "reset" ? (
          <form onSubmit={handleResetPassword} className="mt-5 space-y-4">
            <div>
              <label
                htmlFor="reset-token"
                className="mb-1 block text-xs font-medium text-ink"
              >
                Reset token
              </label>
              <Input
                id="reset-token"
                name="token"
                type="text"
                required
                value={resetToken}
                onChange={(e) => setResetToken(e.target.value)}
              />
            </div>
            <div>
              <label
                htmlFor="reset-new-password"
                className="mb-1 block text-xs font-medium text-ink"
              >
                New password (min 10 characters)
              </label>
              <Input
                id="reset-new-password"
                name="new-password"
                type="password"
                autoComplete="new-password"
                required
                minLength={10}
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
              />
            </div>
            <Button type="submit" size="lg" loading={loading} className="w-full">
              Update Password
            </Button>
          </form>
        ) : null}

        {step === "done" ? (
          <div className="mt-5 space-y-4">
            <div className="rounded-lg border border-success/30 bg-success/10 p-3.5 text-xs text-success">
              Your password has been updated and old sessions were revoked.
            </div>
            <Link
              href="/login"
              className="inline-flex h-10 w-full items-center justify-center rounded-lg bg-brand text-xs font-semibold text-white hover:bg-brand-hover"
            >
              Sign in with new password
            </Link>
          </div>
        ) : null}

        <div className="mt-5 border-t border-line pt-4 text-center text-xs text-muted">
          <Link href="/login" className="font-semibold text-brand hover:underline">
            Back to Sign In
          </Link>
        </div>
      </div>
    </main>
  );
}
