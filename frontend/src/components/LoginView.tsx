import { useState } from "react";
import { motion } from "framer-motion";
import { Lock, Phone, ShieldCheck, User } from "lucide-react";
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
  const [mode, setMode] = useState<"login" | "register">("login");
  const [name, setName] = useState("");
  const [mobile, setMobile] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  function switchMode(nextMode: "login" | "register") {
    setMode(nextMode);
    setError(null);
    setPassword("");
    setConfirmPassword("");
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);

    if (mode === "register") {
      if (password !== confirmPassword) {
        setError(t(lang, "passwordMismatch"));
        return;
      }
      if (password.length < 6) {
        setError("Password must be at least 6 characters.");
        return;
      }
    }

    setLoading(true);
    try {
      const resp =
        mode === "register"
          ? await api.register(name.trim(), mobile.trim(), password)
          : await api.login(mobile.trim(), password);
      setStoredToken(resp.access_token);
      onLogin(resp.user);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : mode === "register"
          ? "Registration failed"
          : "Login failed"
      );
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
          <CardHeader className="space-y-4 pb-3">
            <div
              className="grid grid-cols-2 rounded-xl bg-slate-100 p-1"
              role="tablist"
              aria-label="Authentication mode"
            >
              <button
                type="button"
                role="tab"
                aria-selected={mode === "login"}
                onClick={() => switchMode("login")}
                className={`rounded-lg py-2 text-xs font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 ${
                  mode === "login"
                    ? "bg-white text-indigo-900 shadow-sm"
                    : "text-slate-600 hover:text-slate-900"
                }`}
              >
                {t(lang, "signIn")}
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={mode === "register"}
                onClick={() => switchMode("register")}
                className={`rounded-lg py-2 text-xs font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 ${
                  mode === "register"
                    ? "bg-white text-indigo-900 shadow-sm"
                    : "text-slate-600 hover:text-slate-900"
                }`}
              >
                {t(lang, "registerTab")}
              </button>
            </div>
            <CardTitle className="text-lg text-slate-900">
              {mode === "register" ? t(lang, "createAccount") : t(lang, "signIn")}
            </CardTitle>
          </CardHeader>

          <CardContent className="space-y-4">
            <form onSubmit={handleSubmit} className="space-y-4">
              {mode === "register" && (
                <div className="space-y-1.5">
                  <label htmlFor="auth-name" className="text-xs font-semibold text-slate-700">
                    {t(lang, "fullNameLabel")}
                  </label>
                  <div className="relative">
                    <User className="pointer-events-none absolute left-3.5 top-3 h-4 w-4 text-slate-400" />
                    <input
                      id="auth-name"
                      type="text"
                      value={name}
                      onChange={(e) => setName(e.target.value)}
                      placeholder="e.g. Priya Deshmukh"
                      autoComplete="name"
                      required
                      minLength={2}
                      className="w-full rounded-xl border border-slate-200 bg-slate-50/50 py-2.5 pl-10 pr-3 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-600 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-600/20"
                    />
                  </div>
                </div>
              )}

              <div className="space-y-1.5">
                <label htmlFor="login-mobile" className="text-xs font-semibold text-slate-700">
                  {t(lang, "mobileLabel")}
                </label>
                <div className="relative">
                  <Phone className="pointer-events-none absolute left-3.5 top-3 h-4 w-4 text-slate-400" />
                  <input
                    id="login-mobile"
                    type="tel"
                    value={mobile}
                    onChange={(e) => setMobile(e.target.value)}
                    placeholder="10-digit mobile number"
                    autoComplete="tel"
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
                    placeholder={mode === "register" ? "Minimum 6 characters" : "••••••••"}
                    autoComplete={mode === "register" ? "new-password" : "current-password"}
                    required
                    minLength={mode === "register" ? 6 : 4}
                    className="w-full rounded-xl border border-slate-200 bg-slate-50/50 py-2.5 pl-10 pr-3 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-600 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-600/20"
                  />
                </div>
              </div>

              {mode === "register" && (
                <div className="space-y-1.5">
                  <label htmlFor="auth-confirm-password" className="text-xs font-semibold text-slate-700">
                    {t(lang, "confirmPasswordLabel")}
                  </label>
                  <div className="relative">
                    <Lock className="pointer-events-none absolute left-3.5 top-3 h-4 w-4 text-slate-400" />
                    <input
                      id="auth-confirm-password"
                      type="password"
                      value={confirmPassword}
                      onChange={(e) => setConfirmPassword(e.target.value)}
                      placeholder="Re-enter password"
                      autoComplete="new-password"
                      required
                      minLength={6}
                      className="w-full rounded-xl border border-slate-200 bg-slate-50/50 py-2.5 pl-10 pr-3 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-600 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-600/20"
                    />
                  </div>
                </div>
              )}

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
                {loading
                  ? mode === "register"
                    ? t(lang, "creatingAccount")
                    : t(lang, "signingIn")
                  : mode === "register"
                  ? t(lang, "createAccount")
                  : t(lang, "signIn")}
              </Button>
            </form>

            <p className="pt-1 text-center text-[11px] leading-relaxed text-slate-500">
              {mode === "register"
                ? "New accounts are registered as Citizen accounts."
                : t(lang, "staffLoginNote")}
            </p>
          </CardContent>
        </Card>
      </motion.div>
    </div>
  );
}
