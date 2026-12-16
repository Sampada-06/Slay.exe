import { useState } from "react";
import { motion } from "framer-motion";
import { Lock, Phone, ShieldCheck } from "lucide-react";
import { api, setStoredToken, type UserSummary } from "@/lib/api";
import { t, type UiLang } from "@/lib/i18n";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

interface LoginViewProps {
  onLogin: (user: UserSummary) => void;
  lang: UiLang;
  onLangChange: (lang: UiLang) => void;
}

export function LoginView({ onLogin, lang, onLangChange }: LoginViewProps) {
  const [mobile, setMobile] = useState("9000000001");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const resp = await api.login(mobile.trim(), password);
      setStoredToken(resp.access_token);
      onLogin(resp.user);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Login failed");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center overflow-x-hidden bg-background px-4 py-10">
      <motion.div
        initial={{ opacity: 0, y: 12 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.3 }}
        className="w-full max-w-md space-y-5"
      >
        <div className="flex justify-center">
          <div className="inline-flex rounded-md border border-border bg-muted/40 p-0.5">
            {(
              [
                { code: "en", label: "EN" },
                { code: "hi", label: "हिं" },
                { code: "mr", label: "मरा" },
              ] as const
            ).map((opt) => (
              <button
                key={opt.code}
                type="button"
                onClick={() => onLangChange(opt.code)}
                className={`rounded px-2.5 py-1 text-xs font-medium ${
                  lang === opt.code
                    ? "bg-primary text-primary-foreground"
                    : "text-muted-foreground hover:text-foreground"
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>
        </div>

        <div className="space-y-2 text-center">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-primary/10 text-primary">
            <ShieldCheck className="h-6 w-6" />
          </div>
          <h1 className="text-2xl font-bold tracking-tight">{t(lang, "appTitle")}</h1>
          <p className="text-sm text-muted-foreground">{t(lang, "appSubtitle")}</p>
        </div>

        <Card>
          <CardHeader>
            <CardTitle className="text-lg">{t(lang, "signIn")}</CardTitle>
          </CardHeader>
          <CardContent>
            <form onSubmit={handleSubmit} className="space-y-4">
              <div className="space-y-1.5">
                <label className="text-xs font-medium text-muted-foreground">{t(lang, "mobileLabel")}</label>
                <div className="relative">
                  <Phone className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-muted-foreground" />
                  <input
                    type="text"
                    value={mobile}
                    onChange={(e) => setMobile(e.target.value)}
                    placeholder="9000000001"
                    required
                    className="w-full rounded-md border border-input bg-background py-2 pl-9 pr-3 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
                  />
                </div>
              </div>

              <div className="space-y-1.5">
                <label className="text-xs font-medium text-muted-foreground">{t(lang, "passwordLabel")}</label>
                <div className="relative">
                  <Lock className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-muted-foreground" />
                  <input
                    type="password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="Enter password from your local .env"
                    required
                    className="w-full rounded-md border border-input bg-background py-2 pl-9 pr-3 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
                  />
                </div>
              </div>

              {error && (
                <div className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
                  {error}
                </div>
              )}

              <Button type="submit" className="w-full" disabled={loading}>
                {loading ? t(lang, "signingIn") : t(lang, "signIn")}
              </Button>
            </form>

            <div className="mt-5 space-y-1 rounded-md bg-muted/60 p-3 text-xs text-muted-foreground">
              <p className="font-medium text-foreground">Synthetic demo accounts (set passwords in .env):</p>
              <div className="flex flex-wrap gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => setMobile("9000000001")}
                  className="rounded border border-border bg-background px-2 py-0.5 hover:bg-accent"
                >
                  Citizen: 9000000001
                </button>
                <button
                  type="button"
                  onClick={() => setMobile("9000000002")}
                  className="rounded border border-border bg-background px-2 py-0.5 hover:bg-accent"
                >
                  Officer: 9000000002
                </button>
                <button
                  type="button"
                  onClick={() => setMobile("9000000003")}
                  className="rounded border border-border bg-background px-2 py-0.5 hover:bg-accent"
                >
                  Admin: 9000000003
                </button>
              </div>
            </div>
          </CardContent>
        </Card>
      </motion.div>
    </div>
  );
}
