import type React from 'react';
import { Dialog, DialogHeader } from '@astryxdesign/core/Dialog';
import { Text } from '@astryxdesign/core/Text';
import { Button } from '@astryxdesign/core/Button';

export interface ConfirmDialogProps {
  open: boolean;
  title: string;
  message: string;
  confirmLabel?: string;
  danger?: boolean;
  children?: React.ReactNode;
  onConfirm: () => void;
  onCancel: () => void;
}

// Astryx screen #3: dialog chrome migrated to Dialog/DialogHeader/Text/
// Button. Props and behavior (including the children slot used by the
// sprint-rollover target picker) are unchanged; focus management and
// Escape/backdrop dismissal now come from Astryx instead of the custom
// Modal. DialogHeader takes initial focus (previously the Cancel button).
export function ConfirmDialog({
  open,
  title,
  message,
  confirmLabel = 'Confirm',
  danger = false,
  children,
  onConfirm,
  onCancel
}: ConfirmDialogProps): React.JSX.Element | null {
  if (!open) return null;

  return (
    <Dialog
      isOpen={open}
      onOpenChange={(next: boolean) => { if (!next) onCancel(); }}
      width={384}
    >
      <DialogHeader title={title} />
      <div className="flex flex-col gap-3 px-5 pb-5">
        <Text type="body" color="secondary" size="sm" as="p">
          {message}
        </Text>
        {children}
        <div className="flex gap-2 justify-end">
          <Button label="Cancel" variant="ghost" size="sm" onClick={onCancel} />
          <Button
            label={confirmLabel}
            variant={danger ? 'destructive' : 'primary'}
            size="sm"
            onClick={onConfirm}
          />
        </div>
      </div>
    </Dialog>
  );
}

export default ConfirmDialog;
