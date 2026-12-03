import { Sparkles } from 'lucide-react';
import { GLASS_PILL } from '../constants';

/** Shared "Fix spelling & grammar" trigger. Loading/disabled driven by the caller. */
export function ProofreadButton({ disabled, loading, onFix }: {
  disabled: boolean;
  loading: boolean;
  onFix: () => void;
}): React.JSX.Element {
  return (
    <button
      type="button"
      onClick={onFix}
      disabled={disabled || loading}
      data-testid="proofread-button"
      aria-label="Fix spelling and grammar"
      title="Fix spelling and grammar"
      className={`inline-flex items-center gap-1.5 px-3 py-2 rounded-full text-xs font-medium pointer-coarse:min-h-[44px] disabled:opacity-50 ${GLASS_PILL}`}
    >
      <Sparkles className="w-3.5 h-3.5" />
      {loading ? 'Fixing…' : 'Fix spelling'}
    </button>
  );
}

export default ProofreadButton;
