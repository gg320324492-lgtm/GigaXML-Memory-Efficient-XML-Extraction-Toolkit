export function Logo() {
  return (
    <span className="logo-lockup" role="img" aria-label="GigaXML">
      <svg className="logo-mark" viewBox="0 0 64 64" aria-hidden="true">
        <defs>
          <linearGradient id="gx-logo" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#0d9488" />
            <stop offset="0.55" stopColor="#14b8a6" />
            <stop offset="1" stopColor="#3b82f6" />
          </linearGradient>
        </defs>
        <rect x="2" y="2" width="60" height="60" rx="17" fill="url(#gx-logo)" />
        <g
          fill="none"
          stroke="#fff"
          strokeWidth="4.4"
          strokeLinecap="round"
          strokeLinejoin="round"
        >
          <path d="M34.5 23.2 A 11.5 11.5 0 1 0 37 32.5" />
          <path d="M24 32 H36" />
          <path d="M39 23 L53 41 M53 23 L39 41" />
        </g>
      </svg>
      <span className="word">
        Giga<em>XML</em>
      </span>
    </span>
  );
}
