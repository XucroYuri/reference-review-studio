import type { ComponentProps } from 'react';
import { Slot } from '@radix-ui/react-slot';
const variants = { outline: '', ghost: 'quiet', primary: 'primary' };

type ButtonProps = ComponentProps<'button'> & { asChild?: boolean; variant?: keyof typeof variants; size?: 'icon' };
export function Button({ asChild, variant = 'outline', size, className, ...props }: ButtonProps) {
  const Component = asChild ? Slot : 'button';
  const classes = ['button batch-button', variants[variant], size === 'icon' && 'batch-icon', className];
  return <Component className={classes.filter(Boolean).join(' ')} {...props} />;
}

export function Icon({ name, rotate }: { name: string; rotate?: 'up' | 'down' }) {
  return <svg aria-hidden="true" className={`nav-icon${rotate ? ` turn-${rotate}` : ''}`}><use href={`/icons.svg#${name}`} /></svg>;
}
