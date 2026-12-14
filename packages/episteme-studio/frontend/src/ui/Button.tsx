import {forwardRef, type ComponentPropsWithoutRef} from "react";
import {clsx} from "clsx";

type ButtonProps = ComponentPropsWithoutRef<"button"> & {
  variant?: "primary" | "secondary" | "ghost" | "danger";
  busy?: boolean;
};

/** Render a shell action with consistent interaction states. */
export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  {variant = "secondary", type = "button", busy, disabled, className, ...props},
  ref,
) {
  return (
    <button
      {...props}
      ref={ref}
      type={type}
      className={clsx("app-control app-button", className)}
      data-variant={variant}
      aria-busy={busy || undefined}
      disabled={disabled || busy}
    />
  );
});

type IconButtonProps = ButtonProps & {
  "aria-label": string;
  size?: "default" | "compact";
};

/** Render a compact action with an accessible name for its icon. */
export const IconButton = forwardRef<HTMLButtonElement, IconButtonProps>(function IconButton(
  {variant = "ghost", size = "default", className, ...props},
  ref,
) {
  return (
    <Button
      {...props}
      ref={ref}
      variant={variant}
      className={clsx("shrink-0 p-0", size === "compact" ? "size-5" : "size-7", className)}
    />
  );
});
