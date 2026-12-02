import { useEffect, useRef } from 'react';
import type { MouseEvent as ReactMouseEvent, ReactNode } from 'react';
import { X } from 'lucide-react';
import { GLASS_PANEL } from '../constants';
import Scrollable from './Scrollable';

export const MODAL_HEADER_CLASS =
  'px-6 py-4 border-b border-slate-900/10 dark:border-white/10 flex items-center justify-between';

export const MODAL_CLOSE_BUTTON_CLASS =
  'w-8 h-8 pointer-coarse:w-11 pointer-coarse:h-11 rounded-full hover:bg-white/60 dark:hover:bg-white/10 flex items-center justify-center outline-none focus-visible:ring-2 focus-visible:ring-blue-500/50';

interface ModalProps {
  onClose: () => void;
  /**
   * Esc Request handler (native `cancel` event). Defaults to onClose;
   * TeamModal passes its edit-aware handler (Esc exits edit-mode first).
   */
  onCancel?: () => void;
  /** Header left content (title block). */
  title: ReactNode;
  /** Scroll-body content. */
  children: ReactNode;
  /** Rendered inside the scroll container after children (Close/Cancel row). */
  footer?: ReactNode;
  /** Rendered after the dialog as a sibling (nested confirm dialogs). */
  after?: ReactNode;
  label?: string;
  labelledBy?: string;
  role?: 'dialog' | 'alertdialog';
  zClass?: string;
  maxWidth?: string;
  rounded?: string;
  /** Extra panel classes (e.g. flex-column mobile layouts). */
  panelLayout?: string;
  headerClassName?: string;
  /** X-button aria-label (omit = no aria-label, like most modals); null hides the X. */
  closeLabel?: string | null;
  closeButtonClassName?: string;
  /** Full X-button override (e.g. tooltip-wrapped). Null hides it. */
  closeButton?: ReactNode | null;
  bodyClassName?: string;
  /** Scroll cap for the body; null = no cap. */
  bodyMaxH?: string | null;
  /** False renders a plain div body (no scroll container). */
  scroll?: boolean;
  slim?: boolean;
}

/**
 * Shared modal shell: native <dialog> + showModal() (focus trap, Esc,
 * and focus-return come from the platform) + glass panel + header/X +
 * scroll body (via Scrollable) + footer slot.
 */
export function Modal({
  onClose,
  onCancel,
  title,
  children,
  footer,
  after,
  label,
  labelledBy,
  role = 'dialog',
  zClass = 'z-50',
  maxWidth = 'max-w-lg',
  rounded = 'rounded-[32px]',
  panelLayout = '',
  headerClassName = MODAL_HEADER_CLASS,
  closeLabel,
  closeButtonClassName = MODAL_CLOSE_BUTTON_CLASS,
  closeButton,
  bodyClassName = 'p-6 space-y-4',
  bodyMaxH = '80dvh',
  scroll = true,
  slim = true
}: ModalProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  // Latest-handler refs: the dialog mounts once, callers' closures refresh.
  const closeRef = useRef(onClose);
  closeRef.current = onClose;
  const cancelRef = useRef(onCancel ?? onClose);
  cancelRef.current = onCancel ?? onClose;

  useEffect(() => {
    const dlg = dialogRef.current;
    if (!dlg) return;
    // Opener for explicit focus-return: passive cleanup runs after React
    // detaches the dialog (focused-field removal drops focus to <body>),
    // so native close() restoration alone does not survive unmount.
    const opener = document.activeElement as HTMLElement | null;
    if (!dlg.open) dlg.showModal();
    // Autofocus: an explicit [autofocus] target (e.g. ConfirmDialog's
    // Cancel) or an already-inside focus position wins; otherwise focus
    // the first field so keyboard users land in the form.
    const active = document.activeElement;
    if (!active || active === dlg || !dlg.contains(active)) {
      const explicit = dlg.querySelector('[autofocus]') as HTMLElement | null;
      if (explicit) {
        explicit.focus();
      } else {
        const first = dlg.querySelector(
          'input:not([type="hidden"]):not([disabled]), textarea:not([disabled]), select:not([disabled])'
        ) as HTMLElement | null;
        first?.focus();
      }
    }
    return () => {
      if (dlg.open) dlg.close();
      // Explicit focus-return (see opener note above). Guarded so a
      // simultaneously-opening dialog's autofocus (runs after cleanups)
      // still wins, and dead openers are skipped.
      if (opener && opener.isConnected && typeof opener.focus === 'function') {
        if (document.activeElement === document.body || document.activeElement === null) {
          opener.focus();
        }
      }
    };
  }, []);

  const handleBackdropClick = (e: ReactMouseEvent<HTMLDialogElement>): void => {
    // Backdrop clicks target the <dialog> element itself (backdrop
    // pseudo-element + dialog padding). Anything else — panel content or a
    // portaled dropdown/calendar/time menu (direct <dialog> children via
    // dialogAwarePortalTarget, OUTSIDE .lg-modal-panel) — must keep the
    // modal open. The old closest('.lg-modal-panel') check closed the modal
    // on every in-modal menu selection (e.g. Start-from-template).
    if (e.target === e.currentTarget) closeRef.current();
  };

  const close =
    closeButton !== undefined ? (
      closeButton
    ) : closeLabel === null ? null : (
      <button
        type="button"
        onClick={onClose}
        {...(closeLabel !== undefined ? { 'aria-label': closeLabel } : {})}
        className={closeButtonClassName}
      >
        <X className="w-4 h-4" />
      </button>
    );

  return (
    <>
      <dialog
        ref={dialogRef}
        onClick={handleBackdropClick}
        onCancel={e => {
          e.preventDefault();
          cancelRef.current();
        }}
        role={role}
        aria-modal="true"
        {...(labelledBy !== undefined ? { 'aria-labelledby': labelledBy } : label !== undefined ? { 'aria-label': label } : {})}
        className={`lg-modal-backdrop fixed inset-0 m-0 h-full w-full max-h-none max-w-none border-0 p-4 text-inherit open:flex open:items-center open:justify-center ${zClass} bg-slate-950/35 backdrop-blur-md`}
      >
        <div
          className={`lg-modal-panel w-full ${maxWidth} ${rounded} overflow-hidden ${GLASS_PANEL}${panelLayout ? ` ${panelLayout}` : ''}`}
        >
          <div className={headerClassName}>
            {title}
            {close}
          </div>

          {scroll ? (
            <Scrollable slim={slim} maxH={bodyMaxH ?? undefined} className={bodyClassName}>
              {children}
              {footer}
            </Scrollable>
          ) : (
            <div className={bodyClassName}>
              {children}
              {footer}
            </div>
          )}
        </div>
      </dialog>
      {after}
    </>
  );
}

export default Modal;
