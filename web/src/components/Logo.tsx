export function Logo({ size = 22 }: { size?: number }) {
  return (
    <span className="inline-flex items-center gap-2 select-none" aria-label="Pitwall">
      <svg width={size * 0.9} height={size} viewBox="0 0 18 20" aria-hidden>
        <path d="M5 1h4L4 19H0z" fill="#ff2a2a" />
        <path d="M13 1h4l-5 18H8z" fill="#ff2a2a" opacity=".55" />
      </svg>
      <span className="font-display font-bold tracking-[0.18em] text-white" style={{ fontSize: size * 0.78 }}>PITWALL</span>
    </span>
  );
}
