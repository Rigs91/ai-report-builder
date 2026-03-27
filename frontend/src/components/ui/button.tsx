import type { ButtonHTMLAttributes, PropsWithChildren } from "react";

type Variant = "primary" | "secondary" | "ghost";

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
}

const variants: Record<Variant, string> = {
  primary:
    "bg-accent text-white shadow-[0_12px_28px_rgba(30,106,100,0.24)] hover:bg-[#185952] disabled:bg-[#93b9b5]",
  secondary:
    "border border-line-strong bg-white/70 text-foreground hover:border-accent hover:text-accent disabled:text-muted",
  ghost: "bg-transparent text-muted hover:text-foreground hover:bg-white/70",
};

export function Button({
  children,
  className = "",
  variant = "primary",
  ...props
}: PropsWithChildren<ButtonProps>) {
  return (
    <button
      className={`inline-flex items-center justify-center rounded-full px-5 py-3 text-sm font-semibold transition duration-200 disabled:cursor-not-allowed ${variants[variant]} ${className}`}
      {...props}
    >
      {children}
    </button>
  );
}
