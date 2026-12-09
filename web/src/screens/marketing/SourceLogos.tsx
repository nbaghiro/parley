/* Small marks for the services and files Parley takes candidates from, drawn at 24px for the
   home page's sources flow. Gmail, LinkedIn and Sales Navigator follow their public marks in
   simplified form. Parley's own people data uses the Parley mark: the site doesn't name the
   provider behind it. */

import { Mark } from "@/ui/Mark";

export function Gmail() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <path fill="#4285F4" d="M3.5 19H6V9.7L2 6.7v10.8A1.5 1.5 0 0 0 3.5 19z" />
      <path fill="#34A853" d="M18 19h2.5a1.5 1.5 0 0 0 1.5-1.5V6.7l-4 3V19z" />
      <path fill="#FBBC04" d="M18 5.4v4.3l4-3V5.2c0-1.4-1.6-2.2-2.7-1.4L18 5.4z" />
      <path fill="#EA4335" d="M6 9.7V5.4l6 4.5 6-4.5v4.3l-6 4.5-6-4.5z" />
      <path fill="#C5221F" d="M2 5.2v1.5l4 3V5.4L4.7 3.8C3.6 3 2 3.8 2 5.2z" />
    </svg>
  );
}

export function LinkedIn() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <rect width="24" height="24" rx="5" fill="#0A66C2" />
      <circle cx="7.4" cy="7.3" r="1.5" fill="#fff" />
      <rect x="6.1" y="9.6" width="2.6" height="8.4" fill="#fff" />
      <path
        fill="#fff"
        d="M10.6 9.6h2.5v1.2c.4-.7 1.3-1.4 2.7-1.4 2.7 0 3.2 1.8 3.2 4.1V18h-2.6v-4c0-1 0-2.2-1.4-2.2s-1.7 1.1-1.7 2.2v4h-2.7V9.6z"
      />
    </svg>
  );
}

export function SalesNavigator() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <rect width="24" height="24" rx="5" fill="#0A66C2" />
      <circle cx="12" cy="12" r="6.6" fill="none" stroke="#fff" strokeWidth="1.6" />
      <path fill="#fff" d="M15 9l-1.8 4.2L9 15l1.8-4.2L15 9z" />
    </svg>
  );
}

export function ProfilePdf() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <path fill="#fff" stroke="#cfcfca" strokeWidth="1" d="M6 2.5h8.5l4.5 4.5v14.5H6z" />
      <path fill="#e6e6e2" d="M14.5 2.5V7H19z" />
      <rect x="3.5" y="11.5" width="13" height="6.5" rx="1.2" fill="#E2231A" />
      <text x="10" y="16.4" textAnchor="middle" fontSize="4.6" fontWeight="700" fill="#fff" fontFamily="system-ui">
        PDF
      </text>
    </svg>
  );
}

export function Lettermark({ text, bg, fg, size }: { text: string; bg: string; fg: string; size: number }) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <rect width="24" height="24" rx="5" fill={bg} />
      <text
        x="12"
        y="12"
        dy="0.35em"
        textAnchor="middle"
        fontSize={size}
        fontWeight="700"
        fill={fg}
        fontFamily="system-ui"
        letterSpacing="-0.2"
      >
        {text}
      </text>
    </svg>
  );
}

export function ParleyData() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <rect width="24" height="24" rx="5" fill="#111317" />
      <g transform="translate(4 4)">
        <Mark size={16} fg="#fff" />
      </g>
    </svg>
  );
}
