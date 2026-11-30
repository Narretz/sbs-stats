// The stats-header key for a ranked chart's bar still in progress — today, the
// week or month not yet over — ranked at its figure so far and outlined the
// way barShape's noteOutline outlines a bar.
export function InProgressKey({ period, color, textColor }: { period: string; color: string; textColor: string }) {
  return (
    <span style={{ color: textColor, display: "inline-flex", alignItems: "center", gap: 5 }}>
      <span aria-hidden style={{ width: 9, height: 9, boxSizing: "border-box", border: `1.5px dashed ${color}` }} />
      {period} in progress
    </span>
  );
}
