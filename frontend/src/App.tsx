import { useEffect, useState } from "react";
import {
  Activity,
  Bot,
  FileSearch,
  Layers,
  LayoutDashboard,
  ListChecks,
  LogOut,
  ShieldCheck,
} from "lucide-react";
import { api, getStoredToken, setStoredToken, type UserSummary } from "@/lib/api";
import { t, type UiLang } from "@/lib/i18n";
import { CitizenPortal } from "@/components/CitizenPortal";
import { LoginView } from "@/components/LoginView";
import { OfficerDashboard, type DashboardNavTab } from "@/components/OfficerDashboard";
import { WorkerPortal } from "@/components/WorkerPortal";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

const LANG_OPTIONS: Array<{ code: UiLang; label: string }> = [
  { code: "en", label: "EN" },
  { code: "hi", label: "हिं" },
  { code: "mr", label: "मरा" },
];

export function App() {
  const [user, setUser] = useState<UserSummary | null>(null);
  const [checking, setChecking] = useState(true);
  const [navTab, setNavTab] = useState<DashboardNavTab>("QUEUE");
  const [lang, setLang] = useState<UiLang>("en");

  useEffect(() => {
    const token = getStoredToken();
    if (!token) {
      setChecking(false);
      return;
    }
    api
      .me()
      .then((u) => {
        setUser(u);
        setNavTab(u.role === "admin" ? "OVERVIEW" : "QUEUE");
      })
      .catch(() => setStoredToken(null))
      .finally(() => setChecking(false));
  }, []);

  function handleLogin(loggedIn: UserSummary) {
    setUser(loggedIn);
    setNavTab(loggedIn.role === "admin" ? "OVERVIEW" : "QUEUE");
  }

  function handleLogout() {
    setStoredToken(null);
    setUser(null);
  }

  if (checking) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-50 text-sm font-medium text-slate-600">
        Loading Complain Solver...
      </div>
    );
  }

  if (!user) {
    return <LoginView onLogin={handleLogin} lang={lang} onLangChange={setLang} />;
  }

  const officerNavItems: Array<{ key: DashboardNavTab; label: string; icon: typeof ListChecks }> = [
    { key: "QUEUE", label: t(lang, "queueTab"), icon: ListChecks },
    { key: "INCIDENTS", label: t(lang, "incidentsTab"), icon: Layers },
  ];

  const adminNavItems: Array<{ key: DashboardNavTab; label: string; icon: typeof LayoutDashboard }> = [
    { key: "OVERVIEW", label: "Overview", icon: LayoutDashboard },
    { key: "QUEUE", label: "All Grievances", icon: Activity },
    { key: "POLICIES", label: "Live Policies", icon: ShieldCheck },
    { key: "AUDIT", label: "Audit Logs", icon: FileSearch },
    { key: "AI_MONITORING", label: "AI Monitoring", icon: Bot },
  ];

  return (
    <div className="min-h-screen overflow-x-hidden bg-slate-50/90">
      <header className="sticky top-0 z-20 border-b border-indigo-100/80 bg-gradient-to-r from-indigo-950 via-indigo-900 to-teal-800 text-white shadow-sm">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-2 px-3 py-2.5 sm:px-6">
          {/* Left: Brand + Role/Department indicator */}
          <div className="flex min-w-0 items-center gap-2.5">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-white/15 ring-1 ring-white/25">
              <ShieldCheck className="h-4 w-4 text-teal-200" />
            </div>
            <div className="flex min-w-0 items-center gap-2">
              <span className="truncate text-base font-bold tracking-tight text-white">
                {t(lang, "appTitle")}
              </span>
              {user.role === "citizen" && (
                <Badge className="border-white/20 bg-white/15 text-[10px] uppercase tracking-wider text-white">
                  Citizen
                </Badge>
              )}
              {user.role === "officer" && (
                <Badge className="max-w-[190px] truncate border-teal-300/30 bg-teal-500/20 text-[10px] font-semibold text-teal-100">
                  Officer · {user.department_name || user.department_id || "Dept"}
                </Badge>
              )}
              {user.role === "worker" && (
                <Badge className="max-w-[190px] truncate border-emerald-300/30 bg-emerald-500/20 text-[10px] font-semibold text-emerald-100">
                  Field Worker · {user.department_name || user.department_id || "Dept"}
                </Badge>
              )}
              {user.role === "admin" && (
                <Badge className="border-amber-300/30 bg-amber-400/20 text-[10px] uppercase tracking-wider text-amber-100">
                  Supervisor / Admin
                </Badge>
              )}
            </div>
          </div>

          {/* Center: Role-specific Navigation */}
          {user.role === "officer" && (
            <nav aria-label="Officer navigation" className="inline-flex rounded-full border border-white/20 bg-white/10 p-0.5">
              {officerNavItems.map((item) => {
                const Icon = item.icon;
                return (
                  <button
                    key={item.key}
                    type="button"
                    onClick={() => setNavTab(item.key)}
                    className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-300 ${
                      navTab === item.key ? "bg-teal-500 text-white shadow-sm" : "text-indigo-100 hover:text-white"
                    }`}
                  >
                    <Icon className="h-3.5 w-3.5" />
                    <span>{item.label}</span>
                  </button>
                );
              })}
            </nav>
          )}

          {user.role === "admin" && (
            <nav aria-label="Admin navigation" className="inline-flex flex-wrap rounded-full border border-white/20 bg-white/10 p-0.5">
              {adminNavItems.map((item) => {
                const Icon = item.icon;
                return (
                  <button
                    key={item.key}
                    type="button"
                    onClick={() => setNavTab(item.key)}
                    className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-300 ${
                      navTab === item.key ? "bg-teal-500 text-white shadow-sm" : "text-indigo-100 hover:text-white"
                    }`}
                  >
                    <Icon className="h-3.5 w-3.5" />
                    <span className="hidden sm:inline">{item.label}</span>
                  </button>
                );
              })}
            </nav>
          )}

          {/* Right: Language switcher + User + Logout */}
          <div className="flex flex-wrap items-center gap-2">
            <div
              className="inline-flex rounded-full border border-white/20 bg-white/10 p-0.5"
              role="group"
              aria-label="Language switcher"
            >
              {LANG_OPTIONS.map((opt) => (
                <button
                  key={opt.code}
                  type="button"
                  onClick={() => setLang(opt.code)}
                  className={`rounded-full px-2.5 py-0.5 text-xs font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-300 ${
                    lang === opt.code
                      ? "bg-white text-indigo-900 shadow-sm"
                      : "text-indigo-100 hover:text-white"
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>

            <span className="hidden max-w-[150px] truncate text-xs font-medium text-indigo-100 lg:inline">
              {user.name}
            </span>

            <Button
              size="sm"
              variant="outline"
              onClick={handleLogout}
              aria-label={t(lang, "logout")}
              title={t(lang, "logout")}
              className="h-8 rounded-full border-white/25 bg-white/10 px-3 text-xs font-semibold text-white hover:bg-white/20 hover:text-white"
            >
              <LogOut className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">{t(lang, "logout")}</span>
            </Button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-3 py-5 sm:px-6 sm:py-6">
        {user.role === "citizen" ? (
          <CitizenPortal lang={lang} userEmail={user.email} />
        ) : user.role === "worker" ? (
          <WorkerPortal />
        ) : (
          <OfficerDashboard lang={lang} user={user} activeNav={navTab} onNavigate={setNavTab} />
        )}
      </main>
    </div>
  );
}

export default App;
