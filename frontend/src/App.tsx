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
      <div className="flex min-h-screen items-center justify-center text-sm text-muted-foreground">
        Loading Complain Solver...
      </div>
    );
  }

  if (!user) {
    return <LoginView onLogin={handleLogin} lang={lang} onLangChange={setLang} />;
  }

  return (
    <div className="min-h-screen overflow-x-hidden bg-background">
      <header className="sticky top-0 z-10 border-b border-border bg-card/95 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-2 px-3 py-2.5 sm:px-6">
          <div className="flex min-w-0 items-center gap-2">
            <ShieldCheck className="h-5 w-5 shrink-0 text-primary" />
            <span className="truncate font-bold tracking-tight">{t(lang, "appTitle")}</span>
            <Badge variant="secondary" className="uppercase">
              {user.role}
            </Badge>
          </div>

          <div className="flex flex-wrap items-center gap-1.5 sm:gap-2">
            {/* i18n Language Switcher */}
            <div className="inline-flex rounded-md border border-border bg-muted/40 p-0.5" role="group" aria-label="Language switcher">
              {LANG_OPTIONS.map((opt) => (
                <button
                  key={opt.code}
                  type="button"
                  onClick={() => setLang(opt.code)}
                  className={`rounded px-2 py-1 text-xs font-medium transition-colors ${
                    lang === opt.code
                      ? "bg-primary text-primary-foreground"
                      : "text-muted-foreground hover:text-foreground"
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>

            {user.role !== "citizen" && (
              <div className="flex gap-1">
                <Button
                  size="sm"
                  variant={tab === "officer" ? "default" : "outline"}
                  onClick={() => setTab("officer")}
                  aria-label={t(lang, "officerQueue")}
                  title={t(lang, "officerQueue")}
                >
                  <Users className="h-3.5 w-3.5" />
                  <span className="hidden sm:inline">{t(lang, "officerQueue")}</span>
                </Button>
                <Button
                  size="sm"
                  variant={tab === "citizen" ? "default" : "outline"}
                  onClick={() => setTab("citizen")}
                  aria-label={t(lang, "citizenPortal")}
                  title={t(lang, "citizenPortal")}
                >
                  <MessageSquare className="h-3.5 w-3.5" />
                  <span className="hidden sm:inline">{t(lang, "citizenPortal")}</span>
                </Button>
              </div>
            )}

            <span className="hidden text-xs text-muted-foreground md:inline">{user.name}</span>
            <Button
              size="sm"
              variant="outline"
              onClick={handleLogout}
              aria-label={t(lang, "logout")}
              title={t(lang, "logout")}
            >
              <LogOut className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">{t(lang, "logout")}</span>
            </Button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-3 py-4 sm:px-6 sm:py-6">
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
