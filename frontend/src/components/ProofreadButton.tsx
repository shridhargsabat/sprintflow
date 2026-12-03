import { Sparkles } from 'lucide-react';
import { GLASS_PILL } from '../constants';

export type ProofreadMode = 'fix' | 'improve';

/** Shared proofread trigger. fix = corrections only; improve = reframe for clarity. */
export function ProofreadButton({ mode, disabled, loading, onFix }: {
  mode: ProofreadMode;
  disabled: boolean;
  loading: boolean;
  onFix: () => void;
}): React.JSX.Element {
  const label = mode === 'fix' ? 'Fix spelling' : 'Improve';
  const busy = mode === 'fix' ? 'Fixing…' : 'Improving…';
  const aria = mode === 'fix' ? 'Fix spelling and grammar' : 'Improve clarity and framing';
  return (
    <button
      type="button"
      onClick={onFix}
      disabled={disabled || loading}
      data-testid={mode === 'fix' ? 'proofread-button' : 'proofread-improve-button'}
      aria-label={aria}
      title={aria}
      className={`inline-flex items-center gap-1.5 px-3 py-2 rounded-full text-xs font-medium pointer-coarse:min-h-[44px] disabled:opacity-50 ${GLASS_PILL}`}
    >
      <Sparkles className="w-3.5 h-3.5" />
      {loading ? busy : label}
    </button>
  );
}

export default ProofreadButton;
