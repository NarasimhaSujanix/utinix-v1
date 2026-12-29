// The Utinix mark from the mockup (js/acore.js ulogo): a gradient tile with a "u" and a dot.
// Decorative; the link around it carries the accessible name.
import { useId } from "react";

export function BrandLogo({ size = 40 }: { size?: number }) {
  const id = useId();
  return (
    <svg width={size} height={size} viewBox="0 0 36 36" aria-hidden="true" focusable="false" style={{ display: "block", flex: "none" }}>
      <defs>
        <linearGradient id={id} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#6B96FF" />
          <stop offset="1" stopColor="#2EE6A6" />
        </linearGradient>
      </defs>
      <rect width="36" height="36" rx="10" fill={`url(#${id})`} />
      <path d="M11 9v9.5a7 7 0 0 0 14 0V9" fill="none" stroke="#04111A" strokeWidth="3.4" strokeLinecap="round" />
      <circle cx="18" cy="9" r="2.2" fill="#04111A" />
    </svg>
  );
}
