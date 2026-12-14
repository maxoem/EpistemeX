import {forwardRef, useId, type ComponentPropsWithoutRef, type ReactNode} from "react";
import {clsx} from "clsx";

type InputProps = ComponentPropsWithoutRef<"input">;

/** Render a native input with shell focus and accent styles. */
export const Input = forwardRef<HTMLInputElement, InputProps>(function Input(
  {className, ...props},
  ref,
) {
  return <input {...props} ref={ref} className={clsx("app-control accent-app-heading", className)} />;
});

interface FieldProps {
  label: string;
  description?: string;
  className?: string;
  labelClassName?: string;
  children: (controlProps: {id: string; "aria-describedby"?: string}) => ReactNode;
}

/** Associate a visible label and optional description with its control. */
export function Field({label, description, className, labelClassName, children}: FieldProps) {
  const id = useId();
  const descriptionId = description ? `${id}-description` : undefined;

  return (
    <div className={className}>
      <div className={labelClassName}>
        <label htmlFor={id} className="block text-small font-medium text-app-heading">{label}</label>
        {description && (
          <span id={descriptionId} className="block text-fine text-app-muted">{description}</span>
        )}
      </div>
      {children({id, "aria-describedby": descriptionId})}
    </div>
  );
}
