import { useRef, useState } from "react";
import { motion } from "framer-motion";
import { RecaptchaVerifier, signInWithPhoneNumber, type ConfirmationResult } from "firebase/auth";
import { Lock, Mail, Phone, ShieldCheck, User } from "lucide-react";
import { api, setStoredToken, type UserSummary } from "@/lib/api";
import { firebaseAuth, isFirebaseConfigured } from "@/lib/firebase";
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
  const [mode, setMode] = useState<"login" | "otp" | "register">("login");
  const [name, setName] = useState("");
  const [mobile, setMobile] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [otpCode, setOtpCode] = useState("");
  const [otpSent, setOtpSent] = useState(false);
  const [confirmResult, setConfirmResult] = useState<ConfirmationResult | null>(null);
  const recaptchaRef = useRef<RecaptchaVerifier | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  function switchMode(nextMode: "login" | "otp" | "register") {
    setMode(nextMode);
    setError(null);
    setPassword("");
    setConfirmPassword("");
    setOtpCode("");
    setOtpSent(false);
    setConfirmResult(null);
  }

  function toE164India(raw: string): string {
    const cleaned = raw.trim().replace(/[\s-]/g, "");
    if (cleaned.startsWith("+")) return cleaned;
    const digits = cleaned.replace(/\D/g, "");
    if (digits.length === 10) return `+91${digits}`;
    return `+${digits}`;
  }

  async function handleSendOtp() {
    setError(null);
    if (!isFirebaseConfigured || !firebaseAuth) {
      setError("Firebase Phone Auth is not configured on this environment.");
      return;
    }
    const phoneE164 = toE164India(mobile);
    if (!/^\+\d{10,15}$/.test(phoneE164)) {
      setError("Please enter a valid 10-digit mobile number.");
      return;
    }
    setLoading(true);
    try {
      const container = document.getElementById("firebase-recaptcha-container");
      if (container) container.innerHTML = "";
      if (recaptchaRef.current) {
        try {
          recaptchaRef.current.clear();
        } catch {
          // ignore stale widget cleanup error
        }
        recaptchaRef.current = null;
      }
      recaptchaRef.current = new RecaptchaVerifier(firebaseAuth, "firebase-recaptcha-container", {
        size: "invisible",
      });
      const result = await signInWithPhoneNumber(firebaseAuth, phoneE164, recaptchaRef.current);
      setConfirmResult(result);
      setOtpSent(true);
    } catch (err) {
      console.error("Send OTP error:", err);
      try {
        recaptchaRef.current?.clear();
      } catch {
        // ignore
      }
      recaptchaRef.current = null;
      const container = document.getElementById("firebase-recaptcha-container");
      if (container) container.innerHTML = "";
      const msg = err instanceof Error ? err.message : "Could not send SMS OTP.";
      setError(msg.replace("Firebase: ", ""));
    } finally {
      setLoading(false);
    }
  }

  async function handleVerifyOtp() {
    setError(null);
    if (!confirmResult || otpCode.trim().length < 6) {
      setError("Please enter the 6-digit OTP sent to your phone.");
      return;
    }
    setLoading(true);
    try {
      const cred = await confirmResult.confirm(otpCode.trim());
      const idToken = await cred.user.getIdToken();
      const resp = await api.firebaseLogin(idToken, name.trim() || undefined, email.trim() || undefined);
      setStoredToken(resp.access_token);
      onLogin(resp.user);
    } catch (err) {
      console.error("Verify OTP error:", err);
      const msg = err instanceof Error ? err.message : "Invalid or expired OTP.";
      setError(msg.replace("Firebase: ", ""));
    } finally {
      setLoading(false);
    }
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
          ? await api.register(name.trim(), mobile.trim(), password, email.trim() || undefined)
          : await api.login(mobile.trim(), password, email.trim() || undefined);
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
              className="grid grid-cols-3 rounded-xl bg-slate-100 p-1"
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
                aria-selected={mode === "otp"}
                onClick={() => switchMode("otp")}
                className={`rounded-lg py-2 text-xs font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 ${
                  mode === "otp"
                    ? "bg-white text-indigo-900 shadow-sm"
                    : "text-slate-600 hover:text-slate-900"
                }`}
              >
                Phone OTP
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
              {mode === "register"
                ? t(lang, "createAccount")
                : mode === "otp"
                ? "Sign in with SMS OTP"
                : t(lang, "signIn")}
            </CardTitle>
          </CardHeader>

          <CardContent className="space-y-4">
            <div id="firebase-recaptcha-container" />
            {mode === "otp" ? (
              <div className="space-y-4">
                <div className="space-y-1.5">
                  <label htmlFor="otp-name" className="text-xs font-semibold text-slate-700">
                    Full Name (for new citizens)
                  </label>
                  <div className="relative">
                    <User className="pointer-events-none absolute left-3.5 top-3 h-4 w-4 text-slate-400" />
                    <input
                      id="otp-name"
                      type="text"
                      value={name}
                      onChange={(e) => setName(e.target.value)}
                      placeholder="e.g. Priya Deshmukh"
                      className="w-full rounded-xl border border-slate-200 bg-slate-50/50 py-2.5 pl-10 pr-3 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-600 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-600/20"
                    />
                  </div>
                </div>

                <div className="space-y-1.5">
                  <label htmlFor="otp-mobile" className="text-xs font-semibold text-slate-700">
                    Mobile Number (+91)
                  </label>
                  <div className="relative">
                    <Phone className="pointer-events-none absolute left-3.5 top-3 h-4 w-4 text-slate-400" />
                    <input
                      id="otp-mobile"
                      type="tel"
                      value={mobile}
                      disabled={otpSent}
                      onChange={(e) => setMobile(e.target.value)}
                      placeholder="10-digit mobile number"
                      className="w-full rounded-xl border border-slate-200 bg-slate-50/50 py-2.5 pl-10 pr-3 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-600 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-600/20 disabled:opacity-70"
                    />
                  </div>
                </div>

                <div className="space-y-1.5">
                  <label htmlFor="otp-email" className="text-xs font-semibold text-slate-700">
                    Email (optional — for complaint updates)
                  </label>
                  <div className="relative">
                    <Mail className="pointer-events-none absolute left-3.5 top-3 h-4 w-4 text-slate-400" />
                    <input
                      id="otp-email"
                      type="email"
                      value={email}
                      onChange={(e) => setEmail(e.target.value)}
                      placeholder="you@gmail.com"
                      autoComplete="email"
                      className="w-full rounded-xl border border-slate-200 bg-slate-50/50 py-2.5 pl-10 pr-3 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-600 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-600/20"
                    />
                  </div>
                </div>

                {otpSent && (
                  <div className="space-y-1.5">
                    <label htmlFor="otp-code" className="text-xs font-semibold text-slate-700">
                      6-Digit SMS OTP
                    </label>
                    <input
                      id="otp-code"
                      type="text"
                      inputMode="numeric"
                      maxLength={6}
                      value={otpCode}
                      onChange={(e) => setOtpCode(e.target.value.replace(/\D/g, ""))}
                      placeholder="Enter 6-digit code"
                      className="w-full rounded-xl border border-slate-200 bg-slate-50/50 px-3.5 py-2.5 text-center font-mono text-base tracking-[0.4em] text-slate-900 focus:border-indigo-600 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-600/20"
                    />
                  </div>
                )}

                {error && (
                  <div className="rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs font-medium text-red-700">
                    {error}
                  </div>
                )}

                {!otpSent ? (
                  <Button
                    type="button"
                    disabled={loading || !mobile.trim()}
                    onClick={handleSendOtp}
                    className="h-11 w-full rounded-xl bg-indigo-800 text-sm font-semibold text-white hover:bg-indigo-900"
                  >
                    {loading ? "Sending SMS..." : "Send OTP"}
                  </Button>
                ) : (
                  <div className="space-y-2">
                    <Button
                      type="button"
                      disabled={loading || otpCode.length < 6}
                      onClick={handleVerifyOtp}
                      className="h-11 w-full rounded-xl bg-emerald-700 text-sm font-semibold text-white hover:bg-emerald-800"
                    >
                      {loading ? "Verifying..." : "Verify & Sign in"}
                    </Button>
                    <button
                      type="button"
                      onClick={() => {
                        setOtpSent(false);
                        setOtpCode("");
                        setConfirmResult(null);
                      }}
                      className="w-full text-center text-xs font-medium text-indigo-700 hover:underline"
                    >
                      Change number / resend OTP
                    </button>
                  </div>
                )}
              </div>
            ) : (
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
                <label htmlFor="login-email" className="text-xs font-semibold text-slate-700">
                  Email (optional — for complaint updates)
                </label>
                <div className="relative">
                  <Mail className="pointer-events-none absolute left-3.5 top-3 h-4 w-4 text-slate-400" />
                  <input
                    id="login-email"
                    type="email"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="you@gmail.com"
                    autoComplete="email"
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
            )}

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
