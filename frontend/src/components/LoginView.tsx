import { useState } from "react";
import { motion } from "framer-motion";
import { Lock, Phone, ShieldCheck, UserCheck } from "lucide-react";
import { api, setStoredToken, type UserSummary } from "@/lib/api";
import { t, type UiLang } from "@/lib/i18n";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

interface LoginViewProps {
  onLogin: (user: UserSummary) => void;
  lang: UiLang;
  onLangChange: (lang: UiLang) => void;
}

const LANG_OPTIONS: Array<{ code: UiLang; label: string }> = [
  { code: "en", label: "EN" },
  { code: "hi", label: "हिं" },
  { code: "mr", label: "मरा" },
];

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
    <div className="flex min-h-screen items-center justify-center overflow-x-hidden bg-gradient-to-br from-indigo-50 via-slate-50 to-teal-50 px-4 py-10">
      <motion.div
        initial={{ opacity: 0, y: 12 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.28 }}
        className="w-full max-w-md space-y-6"
      >
        <div className="flex justify-center">
          <div
            className="inline-flex rounded-full border border-indigo-200/80 bg-white/90 p-1 shadow-sm"
            role="group"
            aria-label="Language switcher"
          >
            {LANG_OPTIONS.map((opt) => (
              <button
                key={opt.code}
                type="button"
                onClick={() => onLangChange(opt.code)}
                className={`rounded-full px-3.5 py-1 text-xs font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 ${
                  lang === opt.code
                    ? "bg-indigo-800 text-white shadow-sm"
                    : "text-slate-600 hover:text-indigo-800"
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>
        </div>

        <div className="space-y-2.5 text-center">
          <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-2xl bg-gradient-to-br from-indigo-800 to-teal-600 text-white shadow-md">
            <ShieldCheck className="h-7 w-7" />
          </div>
          <h1 className="text-3xl font-bold tracking-tight text-slate-900">{t(lang, "appTitle")}</h1>
          <p className="text-sm text-slate-600">{t(lang, "appSubtitle")}</p>
        </div>

        <Card className="border-slate-200/90 shadow-lg shadow-indigo-950/5">
          <CardHeader className="pb-3">
            <CardTitle className="text-lg text-slate-900">{t(lang, "signIn")}</CardTitle>
          </CardHeader>
          <CardContent className="space-y-5">
            <form onSubmit={handleSubmit} className="space-y-4">
              <div className="space-y-1.5">
                <label htmlFor="login-mobile" className="text-xs font-semibold text-slate-700">
                  {t(lang, "mobileLabel")}
                </label>
                <div className="relative">
                  <Phone className="pointer-events-none absolute left-3.5 top-3 h-4 w-4 text-slate-400" />
                  <input
                    id="login-mobile"
                    type="text"
                    value={mobile}
                    onChange={(e) => setMobile(e.target.value)}
                    placeholder="9000000001"
                    required
                    className="w-full rounded-xl border border-slate-200 bg-slate-50/50 py-2.5 pl-10 pr-3 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-600 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-600/20"
                  />
                </div>
              </div>

              <div className="space-y-1.5">
                <label htmlFor="login-password" className="text-xs font-semibold text-slate-700">
                  {t(lang, "passwordLabel")}
                </label>
                <div className="relative">
                  <Lock className="pointer-events-none absolute left-3.5 top-3 h-4 w-4 text-slate-400" />
                  <input
                    id="login-password"
                    type="password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="••••••••"
                    required
                    className="w-full rounded-xl border border-slate-200 bg-slate-50/50 py-2.5 pl-10 pr-3 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-600 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-600/20"
                  />
                </div>
              </div>

              {error && (
                <div className="rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs font-medium text-red-700">
                  {error}
                </div>
              )}

              <Button
                type="submit"
                className="h-11 w-full rounded-xl bg-indigo-800 text-sm font-semibold text-white hover:bg-indigo-900"
                disabled={loading}
              >
                {loading ? t(lang, "signingIn") : t(lang, "signIn")}
              </Button>
            </form>

            <div className="rounded-xl border border-teal-200/70 bg-teal-50/50 p-3.5 text-xs text-slate-700">
              <div className="flex items-center gap-1.5 font-semibold text-teal-900">
                <UserCheck className="h-3.5 w-3.5 text-teal-700" />
                Synthetic Demo Accounts (Quick-Fill Mobile)
              </div>
              <p className="mt-0.5 text-[11px] text-slate-600">
                Non-operational demo mobiles. Enter the matching password configured in your local .env.
              </p>
              <div className="mt-2.5 flex flex-wrap gap-2">
                {[
                  { label: "Citizen", num: "9000000001" },
                  { label: "Officer (Public Works)", num: "9000000002" },
                  { label: "Admin", num: "9000000003" },
                ].map((acc) => (
                  <button
                    key={acc.num}
                    type="button"
                    onClick={() => setMobile(acc.num)}
                    className={`rounded-lg border px-2.5 py-1 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 ${
                      mobile === acc.num
                        ? "border-indigo-700 bg-indigo-800 text-white"
                        : "border-slate-200 bg-white text-slate-700 hover:border-indigo-300 hover:text-indigo-800"
                    }`}
                  >
                    {acc.label}: {acc.num}
                  </button>
                ))}
              </div>
            </div>
          </CardContent>
        </Card>
      </motion.div>
    </div>
  );
}
