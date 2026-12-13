import { type ReactNode } from "react";
import { useTheme } from "@/hooks/useTheme";
import { useDocumentTitle } from "@/hooks/useDocumentTitle";
import { useChartHashScroll } from "@/hooks/useChartHashScroll";
import { ChartGrid, LoadingScreen, ErrorScreen } from "@/components/Layout";
import { FONTS } from "@/theme";
import type { LoadState } from "@/types";
import { RankingContext } from "@/hooks/useRanking";
import { MoreControls } from "@/components/MoreControls";
import type { Ranking } from "@/utils/barOrder";

interface PageScaffoldProps {
  // Header
  title: string;
  description: ReactNode;         // rendered inside the <p> (may contain <a> links)
  descriptionStyle?: React.CSSProperties; // merged onto the description <p> (e.g. a max-width)
  dataWindow?: ReactNode;         // usually a <DataWindow …/>; shapes vary per page
  headerExtra?: ReactNode;        // rare extra header content (e.g. SBU Alfa leaderboard)
  // Daily/hourly pages stack the header as a plain block; monthly pages use a
  // flex column with an 8px gap. Preserves each page's existing spacing.
  headerVariant?: "block" | "stack";

  // Sticky controls row. Omitted → the row holds only the share link (the
  // monthly pages when their dataset is too short for a time window to mean
  // anything). Only rendered once `hasData`.
  controls?: ReactNode;
  // A second line of the controls row, under the generic window/scope
  // controls: what narrows the page to part of the dataset (SBS's unit,
  // GSUA's directions).
  filters?: ReactNode;

  // Load gating — identical across every dataset page.
  loadState: LoadState;
  error: string | null;
  hasData: boolean;
  // While the DB loads; omitted → LoadingScreen's default copy. Once it has
  // loaded, the wait is the page's own queries: "Preparing data …".
  loadingMessage?: string;

  // Ready content. When it's a plain chart list, pass `gridChildren` to have the
  // scaffold wrap it in a <ChartGrid>; pass `children` for full control (e.g.
  // pages with several grids or bespoke layout).
  gridChildren?: ReactNode;
  children?: ReactNode;

  // The page's ranking (utils/barOrder), handed to its charts — null or
  // omitted in date order.
  ranking?: Ranking | null;
}

const PREPARING = "Preparing data …";

const HEADER_STACK: React.CSSProperties = { display: "flex", gap: 8, flexDirection: "column", marginBottom: 16 };
const HEADER_BLOCK: React.CSSProperties = { marginBottom: 16 };
const CONTROLS_STICKY: React.CSSProperties = { display: "flex", flexDirection: "column", marginBottom: 20 };
const CONTROLS_ROW: React.CSSProperties = { display: "flex", alignItems: "center", flexWrap: "wrap", gap: "inherit" };

// Shared chrome for a dataset page: header (title + description + data-window),
// the sticky controls row, and the loading / error / ready gate. Pages supply
// their own controls and charts; everything repeated verbatim across pages lives
// here. See the per-dataset pages for usage.
export function PageScaffold({
  title, description, descriptionStyle, dataWindow, headerExtra, headerVariant = "stack",
  controls, filters, loadState, error, hasData, loadingMessage,
  gridChildren, children, ranking = null,
}: PageScaffoldProps) {
  const { theme: t } = useTheme();
  useDocumentTitle(title);
  // Show charts only once rows are actually present (`hasData`), not merely when
  // the DB finished loading. Pages whose row fetch is async (e.g. GSUA reads
  // over a worker) have a window where loadState === "ready" but no rows have
  // arrived — gating on loadState there rendered an empty, padded grid (a stray
  // grey bar on hover). Keep the loading indicator up through that gap.
  const ready = hasData;
  const loading = !hasData && loadState !== "error";
  // Charts only exist once rows have arrived, so a `#<chart>` fragment can't
  // be honoured by the browser at load time — this does it when they appear.
  useChartHashScroll(ready);
  return (
    <div>
      <div style={headerVariant === "block" ? HEADER_BLOCK : HEADER_STACK}>
        <h1 style={{ fontFamily: FONTS.display, fontWeight: 700, fontSize: 24, color: t.text }}>
          {title}
        </h1>
        <p style={{ fontFamily: FONTS.mono, fontSize: 11, color: t.textMuted, marginTop: 3, ...descriptionStyle }}>
          {description}
        </p>
        {dataWindow}
        {headerExtra}
      </div>

      {/* Gated on `ready`, not just on being supplied: until rows arrive there
          is nothing for a day-range / month-range / scope control to act on, so
          showing them over the loading screen offers choices that do nothing.
          Also keeps them off the error screen. */}
      {ready && (
        <div className="page-controls-sticky" style={CONTROLS_STICKY}>
          <div className="page-controls-row" style={CONTROLS_ROW}>
            {controls ?? <MoreControls />}
          </div>
          {filters !== undefined && <div className="page-controls-row" style={CONTROLS_ROW}>{filters}</div>}
        </div>
      )}

      {/* A site's DB loads once for all its pages, often before the page's own
          code has, so a "ready" DB with no rows yet is the page querying it —
          seconds for a slow source (UA losses, RU MoD's diffed view). */}
      {loading && <LoadingScreen message={loadState === "ready" ? PREPARING : loadingMessage} />}
      {loadState === "error" && <ErrorScreen message={error ?? "Unknown error"} />}
      <RankingContext.Provider value={ranking}>
        {ready && gridChildren !== undefined && <ChartGrid>{gridChildren}</ChartGrid>}
        {ready && children}
      </RankingContext.Provider>
    </div>
  );
}
