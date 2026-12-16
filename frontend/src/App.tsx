import { useEffect, useState } from "react";
import { LogOut, MessageSquare, ShieldCheck, Users } from "lucide-react";
import { api, getStoredToken, setStoredToken, type UserSummary } from "@/lib/api";
import { t, type UiLang } from "@/lib/i18n";
import { CitizenPortal } from "@/components/CitizenPortal";
import { LoginView } from "@/components/LoginView";
import { OfficerDashboard } from "@/components/OfficerDashboard";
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
  const [tab, setTab] = useState<"citizen" | "officer">("citizen");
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
        setTab(u.role === "citizen" ? "citizen" : "officer");
      })
      .catch(() => setStoredToken(null))
      .finally(() => setChecking(false));
  }, []);

  function handleLogin(loggedIn: UserSummary) {
    setUser(loggedIn);
    setTab(loggedIn.role === "citizen" ? "citizen" : "officer");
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

  return (
    <div className="min-h-screen overflow-x-hidden bg-slate-50/90">
      <header className="sticky top-0 z-20 border-b border-indigo-100/80 bg-gradient-to-r from-indigo-950 via-indigo-900 to-teal-800 text-white shadow-sm">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-2 px-3 py-2.5 sm:px-6">
          <div className="flex min-w-0 items-center gap-2.5">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-white/15 ring-1 ring-white/25">
              <ShieldCheck className="h-4 w-4 text-teal-200" />
            </div>
            <div className="flex min-w-0 items-center gap-2">
              <span className="truncate text-base font-bold tracking-tight text-white">
                {t(lang, "appTitle")}
              </span>
              <Badge className="border-white/20 bg-white/15 text-[10px] uppercase tracking-wider text-white">
                {user.role}
              </Badge>
            </div>
          </div>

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

            {user.role !== "citizen" && (
              <div className="inline-flex rounded-full border border-white/20 bg-white/10 p-0.5">
                <button
                  type="button"
                  onClick={() => setTab("officer")}
                  aria-label={t(lang, "officerQueue")}
                  title={t(lang, "officerQueue")}
                  className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-300 ${
                    tab === "officer" ? "bg-teal-500 text-white shadow-sm" : "text-indigo-100 hover:text-white"
                  }`}
                >
                  <Users className="h-3.5 w-3.5" />
                  <span className="hidden sm:inline">{t(lang, "officerQueue")}</span>
                </button>
                <button
                  type="button"
                  onClick={() => setTab("citizen")}
                  aria-label={t(lang, "citizenPortal")}
                  title={t(lang, "citizenPortal")}
                  className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-300 ${
                    tab === "citizen" ? "bg-teal-500 text-white shadow-sm" : "text-indigo-100 hover:text-white"
                  }`}
                >
                  <MessageSquare className="h-3.5 w-3.5" />
                  <span className="hidden sm:inline">{t(lang, "citizenPortal")}</span>
                </button>
              </div>
            )}

            <span className="hidden max-w-[160px] truncate text-xs font-medium text-indigo-100 md:inline">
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
        {tab === "officer" && user.role !== "citizen" ? (
          <OfficerDashboard lang={lang} />
        ) : (
          <CitizenPortal lang={lang} />
        )}
      </main>
    </div>
  );
}

export default App;
