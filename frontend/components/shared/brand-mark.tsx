/** Decorative. Put the brand name next to it. */
export function BrandMark() {
  return (
    <span className="grid size-8 place-items-center rounded-lg bg-primary" aria-hidden>
      <svg viewBox="0 0 32 32" className="size-6">
        <path d="M9 22V15M16 22V10M23 22V6" stroke="#0C0D0E" strokeWidth="3.5" strokeLinecap="round" />
      </svg>
    </span>
  );
}
