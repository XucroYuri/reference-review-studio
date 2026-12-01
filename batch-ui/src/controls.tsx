import type { ComponentProps } from 'react';
import { Slot } from '@radix-ui/react-slot';
import { cva, type VariantProps } from 'class-variance-authority';

// Adapted from shadcn/ui's new-york-v4 Button. StudioUI supplies the control tokens.
const buttonVariants = cva('button batch-button shrink-0', {
  variants: {
    variant: { outline: '', ghost: 'quiet', primary: 'primary' },
    size: { default: '', icon: 'batch-icon' },
  },
  defaultVariants: { variant: 'outline', size: 'default' },
});

type ButtonProps = ComponentProps<'button'> & VariantProps<typeof buttonVariants> & { asChild?: boolean };
export function Button({ asChild, variant, size, className, ...props }: ButtonProps) {
  const Component = asChild ? Slot : 'button';
  return <Component data-slot="button" className={buttonVariants({ variant, size, className })} {...props} />;
}

export function Icon({ name, rotate }: { name: string; rotate?: 'up' | 'down' }) {
  return <svg aria-hidden="true" className={`nav-icon${rotate ? ` turn-${rotate}` : ''}`}><use href={`/icons.svg#${name}`} /></svg>;
}
