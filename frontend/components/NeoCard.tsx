import type { CSSProperties, ReactNode } from "react";

interface NeoCardProps {
  children: ReactNode;
  className?: string;
  style?: CSSProperties;
}

export default function NeoCard({ children, className, style }: NeoCardProps) {
  return (
    <div className={`neo-card ${className ?? ""}`} style={style}>
      {children}
    </div>
  );
}
