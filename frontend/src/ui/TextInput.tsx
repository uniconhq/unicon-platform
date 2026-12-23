import { TextInput as MantineTextInput } from '@mantine/core';
import type { ReactNode, Ref } from 'react';
import { useFieldLabel } from './FieldLabel';

/**
 * A one-line field with its label always shown, since a placeholder is gone
 * the moment someone types. `placeholder` is for a format or a default
 * ("10 MB"), which helps only until something is typed; what is needed while
 * typing goes in `description`. `autoFocus` takes the focus inside a dialog
 * too, which otherwise gives it to its first button.
 */
export function TextInput({
  label,
  value,
  onChange,
  description,
  placeholder,
  info,
  error,
  required = false,
  inputMode,
  disabled = false,
  readOnly = false,
  ref,
  onCommit,
  autoFocus = false,
  labelHidden = false,
  width,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  description?: string;
  placeholder?: string;
  info?: ReactNode;
  error?: string;
  required?: boolean;
  inputMode?: 'decimal';
  disabled?: boolean;
  readOnly?: boolean;
  ref?: Ref<HTMLInputElement>;
  onCommit?: (by: 'enter' | 'leave') => void;
  autoFocus?: boolean;
  labelHidden?: boolean;
  width?: 'xs' | 'sm' | 'md' | 'lg';
}) {
  const { inputLabel, id, wrap } = useFieldLabel({ label, info, required });
  return wrap(
    <MantineTextInput
      ref={ref}
      id={id}
      label={labelHidden ? undefined : inputLabel}
      aria-label={labelHidden ? label : undefined}
      description={description}
      placeholder={placeholder}
      error={error}
      value={value}
      onChange={(event) => onChange(event.currentTarget.value)}
      required={required}
      inputMode={inputMode}
      disabled={disabled}
      readOnly={readOnly}
      style={{
        width:
          width === undefined
            ? undefined
            : { xs: '5rem', sm: '12rem', md: '14rem', lg: '16rem' }[width],
        maxWidth: '100%',
      }}
      radius="sm"
      onBlur={onCommit && (() => onCommit('leave'))}
      autoFocus={autoFocus}
      data-autofocus={autoFocus ? true : undefined}
      onKeyDown={(event) => {
        if (event.key === 'Enter' && onCommit !== undefined) {
          event.preventDefault();
          onCommit('enter');
        }
      }}
    />,
  );
}
