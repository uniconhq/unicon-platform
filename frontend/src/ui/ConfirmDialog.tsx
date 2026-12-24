import { Group, Stack } from '@mantine/core';
import { useState, type ReactNode } from 'react';
import { Button } from './Button';
import { Modal } from './Modal';
import { ErrorBlock } from './feedback/ErrorBlock';

/**
 * Stays open while its change is sent, which closing it would not call off, and
 * keeps the words it was open with as it fades away, when its caller has
 * already forgotten the question.
 */
export function ConfirmDialog(props: {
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
  const [open, setOpen] = useState(props);
  if (props.opened && open !== props) setOpen(props);
  const { opened, onClose, onConfirm, loading = false } = props;
  const {
    title,
    children,
    confirm,
    variant = 'primary',
    disabled = false,
    cancel = 'Cancel',
    error = null,
    refused,
  } = opened ? props : open;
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
