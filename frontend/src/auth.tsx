import {
  createContext,
  FormEvent,
  ReactNode,
  useContext,
  useEffect,
  useRef,
  useState,
} from "react";
import { LogOut, ShieldCheck, UserRound } from "lucide-react";
import { useLocation, useNavigate } from "react-router-dom";
import { Account, api, resetAuthenticatedRequests, Usage } from "./types";
import "./auth.css";
import { AccountAction, AccountSettings, RecoveryForm } from "./account";

type AuthState = {
  mode: "local" | "saas";
  user: Account | null;
  usage: Usage | null;
  externalAIEnabled: boolean;
  usageError: string;
  refreshUsage: () => Promise<void>;
  logout: () => Promise<void>;
  refreshUser: () => Promise<void>;
  endSession: (message: string) => void;
};
const AuthContext = createContext<AuthState>({
  mode: "local",
  user: null,
  usage: null,
  externalAIEnabled: false,
  usageError: "",
  refreshUsage: async () => {},
  logout: async () => {},
  refreshUser: async () => {},
  endSession: () => {},
});
export const useAuth = () => useContext(AuthContext);

export function AuthBoundary({ children }: { children: ReactNode }) {
  const location = useLocation();
  const [mode, setMode] = useState<"local" | "saas" | null>(null);
  const [user, setUser] = useState<Account | null>(null);
  const [usage, setUsage] = useState<Usage | null>(null);
  const [external, setExternal] = useState(false);
  const [checking, setChecking] = useState(true);
  const [error, setError] = useState("");
  const [flash, setFlash] = useState("");
  const [deliveryAvailable, setDeliveryAvailable] = useState(false);
  const [deliveryTesting, setDeliveryTesting] = useState(false);
  const [registrationOpen, setRegistrationOpen] = useState(false);
  const epoch = useRef(0);
  function changeAccount(account: Account | null) {
    epoch.current += 1;
    resetAuthenticatedRequests();
    setUsage(null);
    setUser(account);
    if (account) setFlash("");
  }
  useEffect(() => {
    let active = true;
    async function bootstrap() {
      try {
        const config = await api.authConfig();
        if (!active) return;
        setMode(config.mode);
        setExternal(Boolean(config.external_ai_enabled));
        setDeliveryAvailable(Boolean(config.email_delivery_available));
        setDeliveryTesting(Boolean(config.email_delivery_testing));
        setRegistrationOpen(Boolean(config.registration_open));
        if (config.mode === "saas") {
          try {
            const account = await api.me();
            if (active) changeAccount(account);
          } catch {
            /* Missing/expired session stays at sign-in. */
          }
        }
      } catch (e) {
        if (active) setError((e as Error).message);
      } finally {
        if (active) setChecking(false);
      }
    }
    void bootstrap();
    return () => {
      active = false;
    };
  }, []);
  useEffect(() => {
    function expired() {
      changeAccount(null);
    }
    window.addEventListener("repoguard-session-expired", expired);
    return () =>
      window.removeEventListener("repoguard-session-expired", expired);
  }, []);
  async function refreshUsage() {
    const current = epoch.current;
    try {
      const value = await api.usage();
      if (current === epoch.current) {
        setUsage(value);
        setError("");
      }
    } catch (e) {
      if (current === epoch.current) setError((e as Error).message);
    }
  }
  useEffect(() => {
    if (!user) return;
    void refreshUsage();
    const refresh = () => void refreshUsage();
    window.addEventListener("repoguard-usage-updated", refresh);
    return () => window.removeEventListener("repoguard-usage-updated", refresh);
  }, [user?.id]);
  async function logout() {
    await api.logout();
    changeAccount(null);
  }
  async function refreshUser() {
    const current = await api.me();
    if (current.id === user?.id) setUser(current);
    else changeAccount(current);
  }
  function endSession(message: string) {
    setFlash(message);
    changeAccount(null);
  }
  if (
    location.pathname === "/account/verify" ||
    location.pathname === "/account/reset"
  )
    return (
      <AccountAction
        key={location.pathname}
        kind={location.pathname.endsWith("verify") ? "verify" : "reset"}
        onFinished={endSession}
      />
    );
  if (checking)
    return (
      <div className="auth-shell">
        <div className="auth-card" role="status">
          Connecting to your workspace?
        </div>
      </div>
    );
  if (!mode)
    return (
      <div className="auth-shell">
        <div className="auth-card">
          <h1>Workspace unavailable</h1>
          <p role="alert">{error}</p>
          <button onClick={() => window.location.reload()}>Try again</button>
        </div>
      </div>
    );
  if (mode === "saas" && !user)
    return (
      <Login
        onLogin={changeAccount}
        initialNotice={flash}
        registrationOpen={registrationOpen}
        deliveryAvailable={deliveryAvailable}
        deliveryTesting={deliveryTesting}
      />
    );
  return (
    <AuthContext.Provider
      value={{
        mode,
        user,
        usage,
        externalAIEnabled: external,
        usageError: error,
        refreshUsage,
        logout,
        refreshUser,
        endSession,
      }}
    >
      <div key={user?.id ?? "local"}>
        {mode === "saas" && user && !user.email_verified ? (
          <AccountSettings
            embedded
            deliveryAvailable={deliveryAvailable}
            deliveryTesting={deliveryTesting}
          />
        ) : (
          children
        )}
      </div>
    </AuthContext.Provider>
  );
}

function Login({
  onLogin,
  initialNotice,
  registrationOpen,
  deliveryAvailable,
  deliveryTesting,
}: {
  onLogin: (user: Account) => void;
  initialNotice: string;
  registrationOpen: boolean;
  deliveryAvailable: boolean;
  deliveryTesting: boolean;
}) {
  const [register, setRegister] = useState(false),
    [handle, setHandle] = useState(""),
    [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [email, setEmail] = useState("");
  const [forgot, setForgot] = useState(false);
  const [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [notice, setNotice] = useState(initialNotice);
  async function submit(event: FormEvent) {
    event.preventDefault();
    setError("");
    setNotice("");
    if (register && password !== confirmation) {
      setError("Passwords do not match.");
      return;
    }
    setBusy(true);
    try {
      if (register) {
        const result = await api.register(handle, password, email);
        setNotice(result.message);
        setRegister(false);
        setPassword("");
        setConfirmation("");
      } else onLogin(await api.login(handle, password));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  if (forgot)
    return (
      <RecoveryForm
        onBack={() => setForgot(false)}
        deliveryAvailable={deliveryAvailable}
        deliveryTesting={deliveryTesting}
      />
    );
  return (
    <main className="auth-shell">
      <section className="auth-intro">
        <div className="auth-brand">
          <ShieldCheck size={34} />
          <span>
            RepoGuard <b>AI</b>
          </span>
        </div>
        <p className="eyebrow">REPOSITORY INTELLIGENCE PLATFORM</p>
        <h1>Clarity for your next codebase.</h1>
        <p>
          Explore architecture, review potential risks and ask evidence-grounded
          questions in your own workspace.
        </p>
        <div className="auth-assurance">
          <ShieldCheck size={18} /> Your analyses belong to your account.
        </div>
      </section>
      <section className="auth-card" aria-labelledby="auth-title">
        <span className="auth-icon">
          <UserRound size={24} />
        </span>
        <h2 id="auth-title">
          {register ? "Create your workspace" : "Welcome back"}
        </h2>
        <p>
          {register
            ? "Start with your email, a handle and a strong password. Verify your email to unlock analysis."
            : "Sign in to your RepoGuard AI workspace."}
        </p>
        <form onSubmit={submit} aria-busy={busy}>
          {register && (
            <>
              <label htmlFor="auth-email">Email</label>
              <input
                id="auth-email"
                type="email"
                autoComplete="email"
                maxLength={254}
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
            </>
          )}
          <label htmlFor="auth-handle">Handle</label>
          <input
            id="auth-handle"
            value={handle}
            onChange={(e) => setHandle(e.target.value)}
            autoComplete="username"
            pattern="[a-zA-Z0-9_]{3,32}"
            minLength={3}
            maxLength={32}
            required
            placeholder="your_handle"
          />
          <label htmlFor="auth-password">Password</label>
          <input
            id="auth-password"
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete={register ? "new-password" : "current-password"}
            minLength={15}
            maxLength={128}
            required
          />
          <small>
            15-128 characters. Password managers and paste are supported.
          </small>
          {register && (
            <>
              <label htmlFor="auth-confirmation">Confirm password</label>
              <input
                id="auth-confirmation"
                type="password"
                value={confirmation}
                onChange={(e) => setConfirmation(e.target.value)}
                autoComplete="new-password"
                required
              />
            </>
          )}
          {error && (
            <p className="auth-error" role="alert">
              {error}
            </p>
          )}
          {notice && (
            <p className="notice" role="status">
              {notice}
            </p>
          )}
          <button className="primary" disabled={busy} type="submit">
            {busy ? "Please wait?" : register ? "Create account" : "Sign in"}
          </button>
        </form>
        <button
          className="auth-switch"
          disabled={busy}
          onClick={() => {
            if (registrationOpen || register) setRegister(!register);
            setError("");
            setNotice("");
          }}
        >
          {register
            ? "Already have an account? Sign in"
            : "New to RepoGuard AI? Create an account"}
        </button>
        <p className="auth-footnote">
          {!registrationOpen && "Beta registration is currently closed. "}
          GitHub sign-in is not available.{" "}
          {deliveryTesting
            ? "Testing mode: emails are captured for the test harness."
            : deliveryAvailable
              ? "Check your inbox and spam folder for verification and recovery links."
              : "Email delivery is unavailable in this local environment; verification and recovery cannot be completed by email here."}
        </p>
        {!register && (
          <button
            className="auth-switch"
            disabled={busy}
            onClick={() => setForgot(true)}
          >
            Forgot password?
          </button>
        )}
      </section>
    </main>
  );
}

export function AccountMenu() {
  const auth = useAuth(),
    navigate = useNavigate(),
    location = useLocation();
  const [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  if (auth.mode === "local")
    return (
      <span className="local-pill">
        <span />
        LOCAL WORKSPACE
      </span>
    );
  const id = location.pathname.match(/^\/analysis\/([^/]+)/)?.[1];
  async function remove(target: string) {
    if (
      !window.confirm("Delete this analysis and its stored source and vectors?")
    )
      return;
    setBusy(true);
    setError("");
    try {
      const result = await api.deleteAnalysis(target);
      await auth.refreshUsage();
      if (result.state === "deletion_pending")
        setError(
          result.message ??
            "Deletion pending; retry cleanup after indexing stops.",
        );
      else {
        navigate("/");
        window.dispatchEvent(new Event("repoguard-history-updated"));
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <details
        className="account-menu"
        onToggle={(event) => {
          if (event.currentTarget.open) void auth.refreshUsage();
        }}
      >
        <summary>
          <UserRound size={16} />
          {auth.user?.handle}
          <span className="account-plan">{auth.user?.plan}</span>
        </summary>
        <div className="account-popover">
          <strong>Your workspace</strong>
          <button
            className="outline-button"
            onClick={() => setSettingsOpen(true)}
          >
            Account settings
          </button>
          <p>Usage today ? UTC</p>
          {auth.usage ? (
            [
              ["Analysis attempts", "analysis_attempts_per_utc_day"],
              ["Questions", "qa_requests_per_utc_day"],
              ["External AI attempts", "generation_attempts_per_utc_day"],
              ["New indexed chunks", "embedding_new_chunks_per_utc_day"],
            ].map(([label, key]) => {
              const counter = auth.usage?.counters.find(
                (c) => c.metric === key,
              );
              return (
                <div className="quota-row" key={key}>
                  <span>{label}</span>
                  <strong>
                    {counter?.used ?? 0} / {auth.usage?.limits[key]}
                  </strong>
                  {Boolean(counter?.reserved) && (
                    <small>{counter?.reserved} reserved</small>
                  )}
                </div>
              );
            })
          ) : (
            <p role={auth.usageError ? "alert" : "status"}>
              {auth.usageError || "Loading usage?"}
            </p>
          )}
          <small>
            External AI:{" "}
            {auth.externalAIEnabled
              ? "available with per-question consent"
              : "disabled"}
          </small>
          {id && (
            <button
              className="outline-button"
              disabled={busy}
              onClick={() => void remove(id)}
            >
              Delete selected analysis
            </button>
          )}
          {auth.usage?.pending_deletions?.map((target) => (
            <button
              key={target}
              className="outline-button"
              disabled={busy}
              onClick={() => void remove(target)}
            >
              Retry pending source cleanup
            </button>
          ))}
          {error && <p role="alert">{error}</p>}
          <button
            className="outline-button"
            disabled={busy}
            onClick={async () => {
              setBusy(true);
              try {
                await auth.logout();
              } catch (e) {
                setError((e as Error).message);
              } finally {
                setBusy(false);
              }
            }}
          >
            <LogOut size={16} /> Sign out
          </button>
        </div>
      </details>
      {settingsOpen && (
        <AccountSettings onClose={() => setSettingsOpen(false)} />
      )}
    </>
  );
}
