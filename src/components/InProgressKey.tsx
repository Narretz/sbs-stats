// The stats-header key for a ranked chart's bar still in progress — today, the
// week or month not yet over — ranked at its figure so far and drawn in the
// darker shade the period in progress has in date order.
export function InProgressKey({ period, color, textColor }: { period: string; color: string; textColor: string }) {
  return (
    <span style={{ color: textColor }}>
      <span style={{ color }}>■</span> {period} in progress
    </span>
  );
}
