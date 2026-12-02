import { useEffect, useState } from 'react';
import type { FormEvent, ReactElement } from 'react';
import { Eye, EyeOff, Layers } from 'lucide-react';
import { VStack } from '@astryxdesign/core/VStack';
import { Card } from '@astryxdesign/core/Card';
import { Heading, Text } from '@astryxdesign/core/Text';
import { TextInput } from '@astryxdesign/core/TextInput';
import { Button } from '@astryxdesign/core/Button';
import { Banner } from '@astryxdesign/core/Banner';
import { useAuth } from '../auth/AuthContext';
import { api } from '../api';
import { preloadBoardApp } from '../preloadBoardApp';

const DEMO_EMAIL = 'demo@sprintflow.local';
const DEMO_PASSWORD = 'Demo123!';

function friendlyError(err: unknown): string {
  const raw = err instanceof Error ? err.message : String(err);
  try {
    const parsed = JSON.parse(raw) as { detail?: unknown };
    if (typeof parsed.detail === 'string' && parsed.detail) return parsed.detail;
  } catch {
    /* not JSON — fall through */
  }
  if (/failed to fetch|networkerror|load failed/i.test(raw)) {
    return 'Cannot reach the server. Is the backend running?';
  }
  return raw || 'Login failed. Please try again.';
}

// Astryx pilot: first migrated surface. Structure follows the Astryx `login`
// template (Card + VStack + TextInput + Button + Banner); all SprintFlow
// behavior below (demo gating, reason/error, preload, reveal toggle) is
// unchanged from the pre-migration LoginView.
export default function LoginView(): ReactElement {
  const { login, reason, clearReason } = useAuth();
  const [email, setEmail] = useState<string>('');
  const [password, setPassword] = useState<string>('');
  const [showPassword, setShowPassword] = useState<boolean>(false);
  const [error, setError] = useState<string>('');
  const [busy, setBusy] = useState<boolean>(false);
  const [demoEnabled, setDemoEnabled] = useState<boolean>(false);
  const [demoBusy, setDemoBusy] = useState<boolean>(false);

  // Demo affordance is server-gated: 404 (flag off) means "demo disabled".
  useEffect(() => {
    api.getDemoStatus().then(s => setDemoEnabled(s.enabled)).catch(() => setDemoEnabled(false));
  }, []);

  const doLogin = async (loginEmail: string, loginPassword: string): Promise<void> => {
    // MOB-LOW-C/C1: warm the lazy BoardApp chunk so it fetches concurrently
    // with the auth request instead of after it (no post-login waterfall).
    preloadBoardApp();
    setError('');
    clearReason();
    await login(loginEmail.trim(), loginPassword);
  };

  const onSubmit = async (e: FormEvent): Promise<void> => {
    e.preventDefault();
    if (busy) return;
    // TextInput sets aria-required, not native required — keep the
    // empty-submit guard explicit (same message as the login template).
    if (!email || !password) {
      setError('Please enter both email and password.');
      return;
    }
    setBusy(true);
    try {
      await doLogin(email, password);
    } catch (err) {
      setError(friendlyError(err));
    } finally {
      setBusy(false);
    }
  };

  const onTryDemo = async (): Promise<void> => {
    if (busy || demoBusy) return;
    setDemoBusy(true);
    setError('');
    try {
      await api.resetDemo();
      await doLogin(DEMO_EMAIL, DEMO_PASSWORD);
    } catch (err) {
      setError(friendlyError(err));
    } finally {
      setDemoBusy(false);
    }
  };

  return (
    <div
      className="min-h-dvh relative overflow-hidden flex items-center justify-center px-4 text-slate-900 dark:text-slate-100"
      style={{ fontFamily: '-apple-system, BlinkMacSystemFont, "SF Pro Display", "SF Pro Text", "Inter Variable", "Inter", sans-serif', fontSizeAdjust: 'from-font' }}
    >
      {/* Ambient Mesh Wallpaper (visible through and around the card) */}
      <div className="fixed inset-0 -z-10 pointer-events-none overflow-hidden bg-[#f3f5fa] dark:bg-[#050814]">
        <div className="lg-orb-a absolute -top-32 -left-24 w-[520px] h-[520px] rounded-full bg-sky-300/60 dark:bg-blue-600/25 blur-[110px]" />
        <div className="lg-orb-b absolute top-16 right-[-80px] w-[480px] h-[480px] rounded-full bg-violet-300/60 dark:bg-indigo-600/25 blur-[120px]" />
        <div className="lg-orb-c absolute bottom-[-120px] left-1/3 w-[540px] h-[420px] rounded-full bg-rose-200/70 dark:bg-cyan-500/15 blur-[120px]" />
        <div className="lg-orb-d absolute top-1/2 -left-20 w-[340px] h-[340px] rounded-full bg-indigo-200/40 dark:bg-fuchsia-600/15 blur-[110px]" />
      </div>

      <div className="w-full max-w-md">
        <Card padding={8} width="100%">
          <VStack gap={4} hAlign="stretch">
            <VStack gap={2} hAlign="center">
              <div className="w-12 h-12 rounded-full bg-gradient-to-br from-sky-400 via-blue-500 to-indigo-600 text-white flex items-center justify-center shadow-[0_6px_20px_-4px_rgba(37,99,235,0.55),inset_0_1px_1px_rgba(255,255,255,0.6)] shrink-0">
                <Layers className="w-6 h-6" />
              </div>
              <Heading level={2} accessibilityLevel={1}>
                SprintFlow
              </Heading>
              <Text type="body" color="secondary" size="sm">
                Sign in to your workspace
              </Text>
            </VStack>

            {reason && <Banner status="warning" title={reason} role="status" />}
            {error && <Banner status="error" title={error} role="alert" />}

            <form onSubmit={onSubmit}>
              <VStack gap={4} hAlign="stretch">
                <TextInput
                  label="Email"
                  type="email"
                  autoComplete="username"
                  autoCapitalize="none"
                  inputMode="email"
                  enterKeyHint="next"
                  isRequired
                  value={email}
                  onChange={setEmail}
                  placeholder="you@company.com"
                  size="lg"
                />

                <div className="relative">
                  <TextInput
                    label="Password"
                    type={showPassword ? 'text' : 'password'}
                    autoComplete="current-password"
                    enterKeyHint="go"
                    isRequired
                    value={password}
                    onChange={setPassword}
                    placeholder="••••••••"
                    size="lg"
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword(s => !s)}
                    aria-label={showPassword ? 'Hide password' : 'Show password'}
                    className="absolute right-2 bottom-2 p-1.5 rounded-full pointer-coarse:min-w-[44px] pointer-coarse:min-h-[44px] flex items-center justify-center text-slate-500 dark:text-slate-400 hover:bg-slate-500/10 transition outline-none focus-visible:ring-2 focus-visible:ring-sky-400/60"
                  >
                    {showPassword ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                  </button>
                </div>

                <Button
                  label={busy ? 'Signing in…' : 'Sign in'}
                  variant="primary"
                  size="lg"
                  type="submit"
                  isLoading={busy}
                  isDisabled={demoBusy}
                />
              </VStack>
            </form>

            {demoEnabled && (
              <div className="border-t border-slate-500/10 pt-4">
                <Button
                  label={demoBusy ? 'Preparing demo…' : 'Try the demo'}
                  variant="secondary"
                  size="lg"
                  width="100%"
                  isLoading={demoBusy}
                  isDisabled={busy}
                  onClick={() => void onTryDemo()}
                />
                <p className="mt-2 text-center text-[11px] text-slate-500 dark:text-slate-400">Fresh sample workspace · resets on every demo login · local evaluation only</p>
              </div>
            )}
          </VStack>
        </Card>
      </div>
    </div>
  );
}
