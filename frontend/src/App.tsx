import { useEffect, useState } from "react";
import { LogOut, MessageSquare, ShieldCheck, Users } from "lucide-react";
import { api, getStoredToken, setStoredToken, type UserSummary } from "@/lib/api";
import { CitizenPortal } from "@/components/CitizenPortal";
import { LoginView } from "@/components/LoginView";
import { OfficerDashboard } from "@/components/OfficerDashboard";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

export function App() {
  const [user, setUser] = useState<UserSummary | null>(null);
  const [checking, setChecking] = useState(true);
  const [tab, setTab] = useState<"citizen" | "officer">("citizen");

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
    return <LoginView onLogin={handleLogin} />;
  }

  return (
    <div className="min-h-screen bg-background">
      <header className="sticky top-0 z-10 border-b border-border bg-card/95 backdrop-blur">
        <div className="mx-auto flex max-w-7xl items-center justify-between px-4 py-3 sm:px-6">
          <div className="flex items-center gap-2.5">
            <ShieldCheck className="h-5 w-5 text-primary" />
            <span className="font-bold tracking-tight">Complain Solver</span>
            <Badge variant="secondary" className="uppercase">
              {user.role}
            </Badge>
          </div>

          <div className="flex items-center gap-2">
            {user.role !== "citizen" && (
              <div className="flex gap-1">
                <Button
                  size="sm"
                  variant={tab === "officer" ? "default" : "outline"}
                  onClick={() => setTab("officer")}
                >
                  <Users className="h-3.5 w-3.5" />
                  Officer Queue
                </Button>
                <Button
                  size="sm"
                  variant={tab === "citizen" ? "default" : "outline"}
                  onClick={() => setTab("citizen")}
                >
                  <MessageSquare className="h-3.5 w-3.5" />
                  Citizen Portal
                </Button>
              </div>
            )}
            <span className="hidden text-xs text-muted-foreground sm:inline">{user.name}</span>
            <Button size="sm" variant="outline" onClick={handleLogout}>
              <LogOut className="h-3.5 w-3.5" />
              Logout
            </Button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6">
        {tab === "officer" && user.role !== "citizen" ? <OfficerDashboard /> : <CitizenPortal />}
      </main>
    </div>
  );
}

export default App;
