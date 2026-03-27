import type { HTMLAttributes, PropsWithChildren } from "react";

export function Card({ children, className = "", ...props }: PropsWithChildren<HTMLAttributes<HTMLDivElement>>) {
  return (
    <div
      className={`glass-panel rounded-[28px] p-5 ${className}`}
      {...props}
    >
      {children}
    </div>
  );
}
