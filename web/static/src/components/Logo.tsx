export function Logo() {
  return (
    <span className="logo-lockup" role="img" aria-label="GigaXML">
      <svg className="logo-mark" viewBox="0 0 64 64" aria-hidden="true">
        <defs>
          <linearGradient id="gx-logo" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#0b7a72" />
            <stop offset="0.55" stopColor="#0d9488" />
            <stop offset="1" stopColor="#2563eb" />
          </linearGradient>
          <linearGradient id="gx-sheen" x1="0" y1="0" x2="0.75" y2="1">
            <stop offset="0" stopColor="#fff" stopOpacity="0.24" />
            <stop offset="0.55" stopColor="#fff" stopOpacity="0" />
          </linearGradient>
        </defs>
        <rect x="3" y="3" width="58" height="58" rx="16" fill="url(#gx-logo)" />
        <rect x="3" y="3" width="58" height="58" rx="16" fill="url(#gx-sheen)" />
        <rect
          x="3.75"
          y="3.75"
          width="56.5"
          height="56.5"
          rx="15.25"
          fill="none"
          stroke="#fff"
          strokeOpacity="0.18"
          strokeWidth="1.5"
        />
        <g
          fill="none"
          stroke="#fff"
          strokeWidth="5.2"
          strokeLinecap="round"
          strokeLinejoin="round"
        >
          <path d="M31.77 25.06 A10.8 10.8 0 1 0 31.77 38.94" />
          <path d="M23.5 32 H33.5" />
          <path d="M38.5 23 L52 41 M52 23 L38.5 41" />
        </g>
      </svg>
      <span className="word">
        Giga<em>XML</em>
      </span>
    </span>
  );
}
