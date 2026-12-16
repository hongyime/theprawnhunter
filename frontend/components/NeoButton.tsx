import type { CSSProperties, MouseEventHandler, ReactNode } from "react";

interface NeoButtonProps {
  children: ReactNode;
  onClick?: MouseEventHandler<HTMLButtonElement>;
  type?: "button" | "submit" | "reset";
  disabled?: boolean;
  className?: string;
  style?: CSSProperties;
}

export default function NeoButton({
  children,
  onClick,
  type = "button",
  disabled,
  className,
  style,
}: NeoButtonProps) {
  return (
    <button
      type={type}
      onClick={onClick}
      disabled={disabled}
      className={`neo-button ${className ?? ""}`}
      style={style}
    >
      {children}
    </button>
  );
}
