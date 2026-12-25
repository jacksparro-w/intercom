"use client";

import React, { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { CheckCircle2, Eye, EyeOff } from "lucide-react";
import { SagittariuzLogo } from "@/components/brand/SagittariuzLogo";
import { Button, Input } from "@/components/ui/Primitives";
import { ApiError, apiFetch, setCsrfToken } from "@/lib/api";
import type { Department } from "@/types/models";

function RegisterFormContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const inviteFromUrl = searchParams.get("invite") ?? "";

  const [departments, setDepartments] = useState<Department[]>([]);
  const [inviteToken, setInviteToken] = useState(inviteFromUrl);
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [employeeCode, setEmployeeCode] = useState("");
  const [departmentId, setDepartmentId] = useState("");
  const [designation, setDesignation] = useState("");
  const [contactNumber, setContactNumber] = useState("");
  const [joiningDate, setJoiningDate] = useState("");
  const [avatarUrl, setAvatarUrl] = useState("");

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pendingApprovalMsg, setPendingApprovalMsg] = useState<string | null>(
    null
  );

  useEffect(() => {
    apiFetch<Department[]>("/api/departments")
      .then((list) => setDepartments(list))
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (!inviteFromUrl) return;
    apiFetch<{
      email: string;
      employee_code: string;
      full_name: string | null;
      department_id: string | null;
      designation: string | null;
    }>(`/api/auth/invitations/${encodeURIComponent(inviteFromUrl)}`)
      .then((inv) => {
        setEmail(inv.email);
        setEmployeeCode(inv.employee_code);
        if (inv.full_name) setFullName(inv.full_name);
        if (inv.department_id) setDepartmentId(inv.department_id);
        if (inv.designation) setDesignation(inv.designation);
      })
      .catch(() => {});
  }, [inviteFromUrl]);

  const handleRegister = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const res = await apiFetch<{
        user_id: string;
        status: string;
        requires_admin_approval: boolean;
        csrf_token?: string;
      }>("/api/auth/register", {
        method: "POST",
        body: JSON.stringify({
          email,
          password,
          full_name: fullName,
          employee_code: employeeCode,
          department_id: departmentId || null,
          designation: designation || "Employee",
          contact_number: contactNumber || null,
          joining_date: joiningDate || null,
          avatar_url: avatarUrl || null,
          invite_token: inviteToken || null,
        }),
      });

      if (res.requires_admin_approval) {
        setPendingApprovalMsg(
          "Your Sagittariuz employee registration has been submitted and is awaiting administrator approval."
        );
      } else {
        if (res.csrf_token) setCsrfToken(res.csrf_token);
        router.push("/");
      }
    } catch (err) {
      setError(
        err instanceof ApiError ? err.detail : "Registration failed."
      );
    } finally {
      setLoading(false);
    }
  };

  if (pendingApprovalMsg) {
    return (
      <div className="mx-auto w-full max-w-md rounded-2xl border border-line bg-surface p-7 text-center shadow-lg">
        <div className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-full bg-success/15 text-success">
          <CheckCircle2 className="h-6 w-6" />
        </div>
        <h1 className="text-lg font-semibold text-ink">
          Onboarding Request Submitted
        </h1>
        <p className="mt-2 text-xs text-muted">{pendingApprovalMsg}</p>
        <Link
          href="/login"
          className="mt-5 inline-flex h-10 items-center justify-center rounded-lg bg-brand px-5 text-xs font-semibold text-white hover:bg-brand-hover"
        >
          Return to Sign In
        </Link>
      </div>
    );
  }

  return (
    <div className="mx-auto w-full max-w-xl rounded-2xl border border-line bg-surface p-7 shadow-lg">
      <div className="mb-5 flex items-center justify-between">
        <SagittariuzLogo />
        <span className="rounded-md bg-elevated px-2.5 py-1 text-[11px] font-medium text-muted">
          Employee Onboarding
        </span>
      </div>

      <h1 className="text-xl font-semibold tracking-tight text-ink">
        Create your Sagittariuz employee account
      </h1>
      <p className="mt-1 text-xs text-muted">
        Use your authorized @sagittariuz.com email address or administrator invitation token.
      </p>

      {error ? (
        <div
          role="alert"
          className="mt-4 rounded-lg border border-danger/30 bg-danger/10 px-3.5 py-2.5 text-xs font-medium text-danger"
        >
          {error}
        </div>
      ) : null}

      <form
        id="register-form"
        onSubmit={handleRegister}
        className="mt-5 space-y-4"
      >
        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label
              htmlFor="full-name"
              className="mb-1 block text-xs font-medium text-ink"
            >
              Full name
            </label>
            <Input
              id="full-name"
              name="full-name"
              type="text"
              autoComplete="name"
              required
              placeholder="Ananya Sharma"
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
            />
          </div>

          <div>
            <label
              htmlFor="employee-code"
              className="mb-1 block text-xs font-medium text-ink"
            >
              Employee ID
            </label>
            <Input
              id="employee-code"
              name="employee-code"
              type="text"
              required
              placeholder="SGZ-108"
              value={employeeCode}
              onChange={(e) => setEmployeeCode(e.target.value)}
            />
          </div>
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label
              htmlFor="register-email"
              className="mb-1 block text-xs font-medium text-ink"
            >
              Company email
            </label>
            <Input
              id="register-email"
              name="email"
              type="email"
              autoComplete="username"
              spellCheck={false}
              required
              placeholder="employee@sagittariuz.com"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </div>

          <div>
            <label
              htmlFor="new-password"
              className="mb-1 block text-xs font-medium text-ink"
            >
              Password (min 10 characters)
            </label>
            <div className="relative">
              <Input
                id="new-password"
                name="new-password"
                type={showPassword ? "text" : "password"}
                autoComplete="new-password"
                required
                minLength={10}
                placeholder="Strong unique password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="pr-10"
              />
              <button
                type="button"
                onClick={() => setShowPassword((s) => !s)}
                aria-label={showPassword ? "Hide password" : "Show password"}
                className="absolute top-2.5 right-2.5 rounded-md p-1 text-muted hover:text-ink"
              >
                {showPassword ? (
                  <EyeOff className="h-4 w-4" />
                ) : (
                  <Eye className="h-4 w-4" />
                )}
              </button>
            </div>
          </div>
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label
              htmlFor="register-department"
              className="mb-1 block text-xs font-medium text-ink"
            >
              Department
            </label>
            <select
              id="register-department"
              name="department"
              value={departmentId}
              onChange={(e) => setDepartmentId(e.target.value)}
              className="h-10 w-full rounded-lg border border-line-strong bg-surface px-3 text-sm text-ink focus:border-brand focus:outline-none"
            >
              <option value="">Select department</option>
              {departments.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name} ({d.code})
                </option>
              ))}
            </select>
          </div>

          <div>
            <label
              htmlFor="register-designation"
              className="mb-1 block text-xs font-medium text-ink"
            >
              Designation
            </label>
            <Input
              id="register-designation"
              name="organization-title"
              type="text"
              autoComplete="organization-title"
              required
              placeholder="Senior Software Engineer"
              value={designation}
              onChange={(e) => setDesignation(e.target.value)}
            />
          </div>
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label
              htmlFor="register-phone"
              className="mb-1 block text-xs font-medium text-ink"
            >
              Contact number
            </label>
            <Input
              id="register-phone"
              name="tel"
              type="tel"
              autoComplete="tel"
              placeholder="+91-80-4000-1020"
              value={contactNumber}
              onChange={(e) => setContactNumber(e.target.value)}
            />
          </div>

          <div>
            <label
              htmlFor="joining-date"
              className="mb-1 block text-xs font-medium text-ink"
            >
              Joining date
            </label>
            <Input
              id="joining-date"
              name="joining-date"
              type="date"
              value={joiningDate}
              onChange={(e) => setJoiningDate(e.target.value)}
            />
          </div>
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label
              htmlFor="avatar-url"
              className="mb-1 block text-xs font-medium text-ink"
            >
              Profile picture URL (optional)
            </label>
            <Input
              id="avatar-url"
              name="avatar-url"
              type="url"
              placeholder="https://..."
              value={avatarUrl}
              onChange={(e) => setAvatarUrl(e.target.value)}
            />
          </div>

          <div>
            <label
              htmlFor="invite-token"
              className="mb-1 block text-xs font-medium text-ink"
            >
              Admin invitation token (optional)
            </label>
            <Input
              id="invite-token"
              name="invite-token"
              type="text"
              spellCheck={false}
              placeholder="Paste token for instant activation"
              value={inviteToken}
              onChange={(e) => setInviteToken(e.target.value)}
            />
          </div>
        </div>

        <Button
          id="register-submit"
          type="submit"
          size="lg"
          loading={loading}
          className="w-full"
        >
          Create Employee Account
        </Button>
      </form>

      <div className="mt-5 border-t border-line pt-4 text-center text-xs text-muted">
        Already onboarded?{" "}
        <Link
          href="/login"
          className="font-semibold text-brand hover:underline"
        >
          Sign in
        </Link>
      </div>
    </div>
  );
}

export default function RegisterPage() {
  return (
    <main className="flex min-h-dvh flex-col justify-center bg-canvas px-4 py-10">
      <Suspense fallback={null}>
        <RegisterFormContent />
      </Suspense>
    </main>
  );
}
