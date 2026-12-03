import { useCallback, useEffect, useRef, useState } from 'react';
import { MessageSquare } from 'lucide-react';
import { api } from '../api';
import { GLASS_PILL } from '../constants';
import { formatRelativeTime } from '../utils/format';
import type { TaskComment } from '../types';
import { ProofreadButton } from './ProofreadButton';

interface TaskCommentsProps {
  taskId: string;
  canPost: boolean;
}

export function TaskComments({ taskId, canPost }: TaskCommentsProps) {
  const [comments, setComments] = useState<TaskComment[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [draft, setDraft] = useState<string>('');
  const [postError, setPostError] = useState<string | null>(null);
  const [posting, setPosting] = useState<boolean>(false);
  const [fixing, setFixing] = useState<'fix' | 'improve' | null>(null);
  const genRef = useRef<number>(0);
  const [preFix, setPreFix] = useState<string | null>(null);
  const [fixError, setFixError] = useState<string | null>(null);

  const load = useCallback(async (cancelled: { current: boolean }): Promise<void> => {
    try {
      const data = await api.getTaskComments(taskId);
      if (!cancelled.current) {
        setComments(Array.isArray(data) ? data : []);
        setLoadError(null);
      }
    } catch (e) {
      if (!cancelled.current) setLoadError(e instanceof Error ? e.message : 'Comments unavailable right now');
    }
  }, [taskId]);

  useEffect(() => {
    const cancelled = { current: false };
    setComments(null);
    setLoadError(null);
    setDraft('');
    genRef.current++;
    setPostError(null);
    setPreFix(null);
    setFixError(null);
    void load(cancelled);
    return () => { cancelled.current = true; };
  }, [load, taskId]);

  const handlePost = async (): Promise<void> => {
    if (posting) return;
    const body = draft.trim();
    if (!body) {
      setPostError('Write something first — blank comments are not allowed.');
      return;
    }
    setPosting(true);
    setPostError(null);
    try {
      await api.postTaskComment(taskId, body);
      setDraft('');
      genRef.current++;
      setPreFix(null);
      setFixError(null);
      await load({ current: false });
    } catch (e) {
      setPostError(e instanceof Error ? e.message : 'Failed to post comment');
    } finally {
      setPosting(false);
    }
  };

  const handleFix = async (mode: 'fix' | 'improve'): Promise<void> => {
    if (draft.trim().length < 3 || fixing) return;
    const submitGen = genRef.current;
    setFixing(mode);
    setFixError(null);
    try {
      const { corrected } = await api.proofreadText(draft, mode);
      if (genRef.current !== submitGen) return; // Field changed mid-flight — drop the stale completion.
      if (corrected !== draft) {
        if (preFix === null) setPreFix(draft);
        setDraft(corrected);
      }
    } catch {
      if (genRef.current === submitGen) setFixError(mode === 'fix' ? "Couldn't check spelling — try again." : "Couldn't improve the text — try again.");
    } finally {
      setFixing(null);
    }
  };

  const handleUndoFix = (): void => {
    if (preFix === null) return;
    setDraft(preFix);
    setPreFix(null);
    genRef.current++;
  };

  return (
    <div data-testid="task-comments">
      <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400 mb-1.5 flex items-center gap-1.5">
        <MessageSquare className="w-3.5 h-3.5" />
        Comments{comments !== null && comments.length > 0 ? ` (${comments.length})` : ''}
      </p>
      {loadError ? (
        <p className="text-sm italic text-slate-500 dark:text-slate-400">{loadError}</p>
      ) : comments === null ? (
        <p className="text-sm italic text-slate-500 dark:text-slate-400">Loading comments…</p>
      ) : comments.length === 0 ? (
        <p className="text-sm italic text-slate-500 dark:text-slate-400">No comments yet</p>
      ) : (
        <ul className="space-y-2.5">
          {comments.map(comment => (
            <li key={comment.id} data-testid={`comment-${comment.id}`} className="min-w-0">
              <div className="flex items-baseline justify-between gap-3">
                <span className="text-sm font-semibold truncate">{comment.author}</span>
                <span
                  className="shrink-0 text-xs text-slate-500 dark:text-slate-400"
                  title={comment.createdAt}
                >
                  {formatRelativeTime(comment.createdAt)}
                </span>
              </div>
              <p className="text-sm text-slate-700 dark:text-slate-200 whitespace-pre-wrap break-words">{comment.body}</p>
            </li>
          ))}
        </ul>
      )}
      {canPost && (
        <div className="mt-3 space-y-2">
          <textarea
            value={draft}
            onChange={e => { setDraft(e.target.value); setPreFix(null); genRef.current++; }}
            placeholder="Write a comment…"
            rows={3}
            maxLength={2000}
            data-testid="comment-input"
            aria-label="Write a comment"
            className="w-full rounded-2xl px-3 py-2 text-sm bg-slate-900/[0.05] dark:bg-black/25 backdrop-blur-xl border border-white/60 dark:border-white/[0.14] outline-none transition focus:border-blue-400/60 focus-visible:ring-2 focus-visible:ring-blue-500/50 field-text placeholder:text-slate-500 dark:placeholder:text-slate-400 resize-y"
          />
          {postError && (
            <p role="alert" data-testid="comment-error" className="text-sm text-rose-600 dark:text-rose-400">{postError}</p>
          )}
          {fixError && (
            <p role="alert" data-testid="proofread-error" className="text-sm text-rose-600 dark:text-rose-400">{fixError}</p>
          )}
          <div className="flex items-center gap-2 flex-wrap">
            <button
              type="button"
              onClick={() => { void handlePost(); }}
              disabled={posting}
              data-testid="comment-post"
              className={`inline-flex items-center gap-1.5 px-4 py-2 rounded-full text-xs font-semibold pointer-coarse:min-h-[44px] disabled:opacity-50 ${GLASS_PILL}`}
            >
              {posting ? 'Posting…' : 'Post'}
            </button>
            <ProofreadButton mode="fix" disabled={draft.trim().length < 3 || draft.length > 2000 || fixing !== null} loading={fixing === 'fix'} onFix={() => { void handleFix('fix'); }} />
            <ProofreadButton mode="improve" disabled={draft.trim().length < 3 || draft.length > 2000 || fixing !== null} loading={fixing === 'improve'} onFix={() => { void handleFix('improve'); }} />
            {preFix !== null && (
              <button
                type="button"
                onClick={handleUndoFix}
                data-testid="proofread-undo"
                className="text-xs font-medium text-blue-600 dark:text-blue-400 hover:underline px-1 py-2 pointer-coarse:min-h-[44px]"
              >
                Undo
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

export default TaskComments;
