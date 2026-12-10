import { FormEvent, ReactNode, useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { ShieldCheck, X } from "lucide-react";
import { useAuth } from "./auth";
import { api } from "./types";

function Notice({ error, notice }: { error: string; notice: string }) {
  return (
    <>
      {error && (
        <p role="alert" className="auth-error">
          {error}
        </p>
      )}
      {notice && (
        <p role="status" className="notice">
          {notice}
        </p>
      )}
    </>
  );
}
function PasswordInput({
  id,
  label,
  value,
  onChange,
  newPassword = false,
}: {
  id: string;
  label: string;
  value: string;
  onChange: (v: string) => void;
  newPassword?: boolean;
}) {
  return (
    <>
      <label htmlFor={id}>{label}</label>
      <input
        id={id}
        type="password"
        minLength={15}
        maxLength={128}
        autoComplete={newPassword ? "new-password" : "current-password"}
        required
        value={value}
        onChange={(e) => onChange(e.target.value)}
      />
    </>
  );
}
function DeliveryNote({
  available,
  testing,
}: {
  available?: boolean;
  testing?: boolean;
}) {
  return (
    <p className="auth-footnote">
      {testing
        ? "Testing mode: emails are captured for the test harness."
        : available
          ? "Check your inbox and spam folder for your account link."
          : "No live email delivery is configured. A local operator must use the controlled testing adapter to complete email flows."}
    </p>
  );
}
function Card({ children }: { children: ReactNode }) {
  return (
    <main className="auth-shell account-single">
      <section className="auth-card">
        <ShieldCheck size={28} />
        {children}
      </section>
    </main>
  );
}

export function RecoveryForm({
  onBack,
  deliveryAvailable,
  deliveryTesting,
}: {
  onBack: () => void;
  deliveryAvailable: boolean;
  deliveryTesting?: boolean;
}) {
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [notice, setNotice] = useState("");
  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api.lifecycle("recovery/request", { email });
      setNotice(result.message ?? "Request accepted.");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Card>
      <h1>Recover your account</h1>
      <p>
        Enter your registered email. Recovery links expire after 15 minutes and
        can be used once.
      </p>
      <form onSubmit={submit} aria-busy={busy}>
        <label htmlFor="recovery-email">Email</label>
        <input
          id="recovery-email"
          type="email"
          autoComplete="email"
          required
          maxLength={254}
          value={email}
          onChange={(e) => setEmail(e.target.value)}
        />
        <Notice error={error} notice={notice} />
        <button className="primary" disabled={busy}>
          {busy ? "Requesting..." : "Request recovery link"}
        </button>
      </form>
      <DeliveryNote available={deliveryAvailable} testing={deliveryTesting} />
      <button className="auth-switch" disabled={busy} onClick={onBack}>
        Back to sign in
      </button>
    </Card>
  );
}

export function AccountAction({
  kind,
  onFinished,
}: {
  kind: "verify" | "reset";
  onFinished: (message: string) => void;
}) {
  const location = useLocation(),
    navigate = useNavigate();
  const [token, setToken] = useState(
    () => new URLSearchParams(window.location.hash.slice(1)).get("token") ?? "",
  );
  const [password, setPassword] = useState(""),
    [confirmation, setConfirmation] = useState("");
  const [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [notice, setNotice] = useState("");
  // Fragments are never sent over HTTP. Replace history immediately after capture;
  // retain the action secret only in component state and erase it after success.
  useEffect(() => {
    navigate(location.pathname, { replace: true });
  }, [navigate, location.pathname]);
  async function submit(e: FormEvent) {
    e.preventDefault();
    setError("");
    if (kind === "reset" && password !== confirmation) {
      setError("Passwords do not match.");
      return;
    }
    setBusy(true);
    try {
      const result = await api.lifecycle(
        kind === "verify" ? "verification/consume" : "recovery/reset",
        { token, ...(kind === "reset" ? { password } : {}) },
      );
      setNotice(result.message ?? "Completed.");
      setToken("");
      setPassword("");
      setConfirmation("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Card>
      <h1>
        {kind === "verify" ? "Verify your email" : "Choose a new password"}
      </h1>
      <p>
        {kind === "verify"
          ? "Verification unlocks repository analysis. This link expires after 24 hours."
          : "A successful reset revokes all sessions. You will need to sign in again."}
      </p>
      {!token && !notice ? (
        <p role="alert" className="auth-error">
          The link is missing its token or has already been cleared. Request a
          fresh link from sign-in or account settings.
        </p>
      ) : null}
      <form onSubmit={submit} aria-busy={busy}>
        {kind === "reset" && !notice && (
          <>
            <PasswordInput
              id="reset-password"
              label="New password"
              value={password}
              onChange={setPassword}
              newPassword
            />
            <PasswordInput
              id="reset-confirm"
              label="Confirm new password"
              value={confirmation}
              onChange={setConfirmation}
              newPassword
            />
          </>
        )}
        <Notice error={error} notice={notice} />
        {!notice && (
          <button className="primary" disabled={busy || !token}>
            {busy
              ? "Processing..."
              : kind === "verify"
                ? "Verify email"
                : "Reset password"}
          </button>
        )}
      </form>
      <button
        className="auth-switch"
        disabled={busy}
        onClick={() => {
          setToken("");
          onFinished(notice);
          navigate("/", { replace: true });
        }}
      >
        Back to sign in
      </button>
    </Card>
  );
}

export function AccountSettings({
  embedded = false,
  onClose,
  deliveryAvailable,
  deliveryTesting,
}: {
  embedded?: boolean;
  onClose?: () => void;
  deliveryAvailable?: boolean;
  deliveryTesting?: boolean;
}) {
  const auth = useAuth();
  const [email, setEmail] = useState(auth.user?.email ?? ""),
    [password, setPassword] = useState("");
  const [replacement, setReplacement] = useState(""),
    [repeat, setRepeat] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [notice, setNotice] = useState("");
  const dialog = useRef<HTMLElement>(null);
  useEffect(() => {
    if (embedded) return;
    const previous = document.activeElement as HTMLElement | null;
    dialog.current?.focus();
    return () => previous?.focus();
  }, [embedded]);
  async function perform(
    action: string,
    body: Record<string, string>,
    endSession = false,
  ) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api.lifecycle(action, body);
      setPassword("");
      setReplacement("");
      setRepeat("");
      setConfirmation("");
      const message = result.message ?? "Request accepted.";
      if (endSession) {
        auth.endSession(message);
        return;
      }
      setNotice(message);
      await auth.refreshUser();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const content = (
    <>
      <div className="account-heading">
        <h1 id="account-title">
          {embedded ? "Verify your workspace" : "Account settings"}
        </h1>
        {onClose && (
          <button
            aria-label="Close account settings"
            className="auth-switch"
            onClick={onClose}
          >
            <X size={20} />
          </button>
        )}
      </div>
      <p>
        {auth.user?.handle} ·{" "}
        {auth.user?.email_verified
          ? "Email verified"
          : "Email verification required"}
      </p>
      {embedded && (
        <p>
          Verify an email address before using repository analysis, Q&A or
          indexing. Existing snapshots remain protected.
        </p>
      )}
      <Notice error={error} notice={notice} />
      <section aria-labelledby="email-heading">
        <h2 id="email-heading">Email verification</h2>
        {!auth.user?.email ? (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void perform("account/email", { email, password });
            }}
            aria-busy={busy}
          >
            <label htmlFor="enroll-email">Email</label>
            <input
              id="enroll-email"
              type="email"
              maxLength={254}
              autoComplete="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
            <PasswordInput
              id="enroll-password"
              label="Confirm current password"
              value={password}
              onChange={setPassword}
            />
            <button className="primary" disabled={busy}>
              Enroll email and request verification
            </button>
          </form>
        ) : (
          <>
            <p>{auth.user.email}</p>
            {!auth.user.email_verified && (
              <button
                className="outline-button"
                disabled={busy}
                onClick={() =>
                  void perform("verification/request", {
                    email: auth.user!.email!,
                  })
                }
              >
                Request a new verification link
              </button>
            )}
          </>
        )}
        {!auth.user?.email_verified && (
          <button
            className="outline-button"
            disabled={busy}
            onClick={async () => {
              setBusy(true);
              setError("");
              try {
                await auth.refreshUser();
                setNotice("Account status refreshed.");
              } catch (e) {
                setError((e as Error).message);
              } finally {
                setBusy(false);
              }
            }}
          >
            I have verified — refresh status
          </button>
        )}
        {embedded && (
          <DeliveryNote
            available={deliveryAvailable}
            testing={deliveryTesting}
          />
        )}
      </section>
      <section aria-labelledby="password-heading">
        <h2 id="password-heading">Change password</h2>
        <p>
          Confirm your current password. All sessions will be revoked after the
          change.
        </p>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (replacement !== repeat) {
              setError("New passwords do not match.");
              return;
            }
            void perform(
              "account/password",
              { password, new_password: replacement },
              true,
            );
          }}
          aria-busy={busy}
        >
          <PasswordInput
            id="change-current"
            label="Current password"
            value={password}
            onChange={setPassword}
          />
          <PasswordInput
            id="change-new"
            label="New password"
            value={replacement}
            onChange={setReplacement}
            newPassword
          />
          <PasswordInput
            id="change-repeat"
            label="Confirm new password"
            value={repeat}
            onChange={setRepeat}
            newPassword
          />
          <button className="primary" disabled={busy}>
            Change password and sign out
          </button>
        </form>
      </section>
      <section className="account-danger" aria-labelledby="delete-heading">
        <h2 id="delete-heading">Delete account</h2>
        <p>
          This revokes all sessions and deletes your active repository source
          and vectors. In-flight native work may delay final cleanup.
          De-identified usage is retained; backups require operator retention
          and erasure procedures.
        </p>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void perform("account/delete", { password, confirmation }, true);
          }}
          aria-busy={busy}
        >
          <PasswordInput
            id="delete-password"
            label="Confirm password to delete"
            value={password}
            onChange={setPassword}
          />
          <label htmlFor="delete-confirmation">
            Type DELETE {auth.user?.handle}
          </label>
          <input
            id="delete-confirmation"
            autoComplete="off"
            required
            value={confirmation}
            onChange={(e) => setConfirmation(e.target.value)}
            maxLength={64}
          />
          <button
            className="outline-button"
            disabled={busy || confirmation !== `DELETE ${auth.user?.handle}`}
          >
            Permanently delete account
          </button>
        </form>
      </section>
      {embedded && (
        <button
          className="auth-switch"
          disabled={busy}
          onClick={() => void auth.logout()}
        >
          Sign out
        </button>
      )}
    </>
  );
  if (embedded) return <Card>{content}</Card>;
  return (
    <div
      className="account-overlay"
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          onClose?.();
          return;
        }
        if (event.key === "Tab") {
          const nodes = dialog.current?.querySelectorAll<HTMLElement>(
            "button:not(:disabled),input:not(:disabled),[href]",
          );
          if (!nodes?.length) return;
          const first = nodes[0],
            last = nodes[nodes.length - 1];
          if (
            event.shiftKey &&
            (document.activeElement === first ||
              document.activeElement === dialog.current)
          ) {
            event.preventDefault();
            last.focus();
          } else if (!event.shiftKey && document.activeElement === last) {
            event.preventDefault();
            first.focus();
          }
        }
      }}
    >
      <section
        ref={dialog}
        className="auth-card account-settings"
        role="dialog"
        aria-modal="true"
        aria-labelledby="account-title"
        tabIndex={-1}
      >
        {content}
      </section>
    </div>
  );
}
