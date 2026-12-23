import { Group, Stack } from '@mantine/core';
import type { ReactNode } from 'react';
import { Button } from './Button';
import { Modal } from './Modal';
import { ErrorBlock } from './feedback/ErrorBlock';

/** Stays open while its change is sent, which closing it would not call off. */
export function ConfirmDialog({
  opened,
  onClose,
  title,
  children,
  confirm,
  onConfirm,
  variant = 'primary',
  loading = false,
  disabled = false,
  cancel = 'Cancel',
  error = null,
  refused,
}: {
  opened: boolean;
  onClose: () => void;
  title: string;
  children: ReactNode;
  confirm: string;
  onConfirm: () => void;
  variant?: 'primary' | 'danger';
  loading?: boolean;
  disabled?: boolean;
  cancel?: string;
  error?: unknown;
  refused?: string;
}) {
  return (
    <Modal opened={opened} onClose={onClose} title={title} dismissable={!loading}>
      <Stack gap="sm">
        {children}
        {error !== null && error !== undefined && (
          <ErrorBlock error={error} compact alert heading={refused} />
        )}
        <Group gap="xs">
          <Button
            variant={variant}
            loading={loading}
            disabled={disabled}
            onClick={onConfirm}
          >
            {confirm}
          </Button>
          <Button variant="secondary" disabled={loading} onClick={onClose}>
            {cancel}
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}
