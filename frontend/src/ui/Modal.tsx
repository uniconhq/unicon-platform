import { Modal as MantineModal, ModalStackContext } from '@mantine/core';
import {
  use,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  type FocusEvent,
  type ReactNode,
} from 'react';

function focusOn(element: Element | null) {
  if (element instanceof HTMLElement) element.focus({ preventScroll: true });
}

/**
 * What Mantine's stack leaves out. It never hears that a dialog was unmounted
 * while open, which would keep the one behind hidden. And it does not put the
 * focus back where it was, on the page or in the dialog behind.
 */
function useInStack(id: string, opened: boolean) {
  const stack = use(ModalStackContext);
  const removeModal = useRef(stack?.removeModal);
  useEffect(() => {
    if (!opened) return undefined;
    const remove = removeModal.current;
    const before = document.activeElement;
    return () => {
      remove?.(id);
      const atClose = document.activeElement;
      window.setTimeout(() => {
        const now = document.activeElement;
        // Unless the page has moved it somewhere of its own.
        if (now === null || now === document.body || now === atClose) focusOn(before);
      }, 10);
    };
  }, [id, opened]);

  const front = opened && stack?.currentId === id;
  const inside = useRef<Element | null>(null);
  const last = useRef<Element | null>(null);
  // In front again, its focus trap goes to its first control: this reads where
  // the focus was before that, and goes there after it.
  useLayoutEffect(() => {
    if (front) last.current = inside.current;
  }, [front]);
  useEffect(() => {
    if (!front) return undefined;
    const back = window.setTimeout(() => focusOn(last.current));
    return () => window.clearTimeout(back);
  }, [front]);

  // React also tells of the focus in a dialog drawn from inside this one.
  return ({ currentTarget, target }: FocusEvent) => {
    if (currentTarget.contains(target)) inside.current = target;
  };
}

/**
 * Mantine's Modal, kept for its focus trap, escape handling and scroll lock.
 * Each joins the app's one stack, so of two open at once only the last opened
 * shows and hears Escape.
 * `dismissable: false` is for the session-expired modal, and for one whose
 * work cannot be called off once it has started.
 */
export function Modal({
  opened,
  onClose,
  title,
  children,
  dismissable = true,
  wide = false,
}: {
  opened: boolean;
  onClose: () => void;
  title: string;
  children: ReactNode;
  dismissable?: boolean;
  wide?: boolean;
}) {
  const id = useId();
  const noteFocus = useInStack(id, opened);
  return (
    <MantineModal
      stackId={id}
      opened={opened}
      // In a stack, Mantine closes on Escape whatever `closeOnEscape` says.
      onClose={dismissable ? onClose : () => {}}
      onFocus={noteFocus}
      title={title}
      centered
      size={wide ? 'xl' : 'md'}
      radius="md"
      withCloseButton={dismissable}
      closeButtonProps={{ 'aria-label': 'Close' }}
      closeOnClickOutside={dismissable}
      styles={{
        content: { background: 'var(--unicon-body)' },
        header: { background: 'var(--unicon-body)' },
        title: { fontWeight: 700, fontSize: 15 },
      }}
    >
      {children}
    </MantineModal>
  );
}
