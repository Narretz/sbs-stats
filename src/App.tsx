import { Suspense } from "react";
import { useTheme } from "@/hooks/useTheme";
import { ThemeProvider } from "@/hooks/ThemeProvider";
import { StatScopeProvider } from "@/hooks/StatScopeProvider";
import { SbsDatabaseProvider, SbsUnitsDatabaseProvider, SbuAlfaDatabaseProvider, RubikonDatabaseProvider } from "@/context/databases";
import { SITE_REGISTRY, type SiteConfig } from "@/sites/registry";
import { useAppRoute } from "@/hooks/useAppRoute";
import { RouteProvider } from "@/hooks/RouteContext";
import { ChartPinProvider } from "@/hooks/ChartPinProvider";
import { ShareParamsProvider } from "@/hooks/ShareParamsProvider";
import { ChartSheet } from "@/components/ChartSheet";
import { SiteHeader, SpecialViewHeader } from "@/components/SiteHeader";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { ErrorScreen, LoadingScreen } from "@/components/Layout";
import { JSON_SITE_PAGES } from "@/sites/jsonSites";
import type { Page, Site } from "@/types";
import { lazyPage } from "@/sites/lazyPage";

const ComparePage = lazyPage(() => import("@/pages/ComparePage"), "ComparePage");
const HomePage = lazyPage(() => import("@/pages/HomePage"), "HomePage");

function PageShell({ children }: { children: React.ReactNode }) {
  return (
    <main style={{ maxWidth: 1400, margin: "0 auto", padding: "32px 20px 64px" }}>
      {/* Pages are their own chunks (sites/lazyPage): the header stays put
          while a page's first load fetches its code. */}
      <Suspense fallback={<LoadingScreen message="Loading page..." />}>
        {children}
      </Suspense>
    </main>
  );
}

function ErrorShell({ children }: { children: React.ReactNode }) {
  return (
    <ErrorBoundary fallback={(e) => <PageShell><ErrorScreen message={e.message} /></PageShell>}>
      {children}
    </ErrorBoundary>
  );
}

// Header + active page for one DB-backed site. Reads the site's refresh/load
// state from its consumer hook (so it must render inside the site's provider).
function SiteShell({
  entry, page, pages, site, setSite, setPage,
}: {
  entry: SiteConfig;
  page: Page; pages: Page[]; site: Site;
  setSite: (s: Site) => void; setPage: (p: Page) => void;
}) {
  const { loadState, refresh, lastRefreshed, refreshCount, refreshIntervalMs } = entry.useDbContext();
  const PageComponent = entry.pages[page];
  return (
    <>
      <SiteHeader
        site={site} page={page} pages={pages}
        onSiteChange={setSite} onPageChange={setPage}
        lastRefreshed={lastRefreshed} refreshCount={refreshCount}
        onRefresh={refresh} isLoading={loadState === "loading"}
        refreshIntervalMs={refreshIntervalMs}
      />
      <PageShell>
        {PageComponent && <PageComponent refreshKey={refreshCount} />}
      </PageShell>
    </>
  );
}

// Generic replacement for the former per-site *Root components: wraps the
// registry entry's provider and renders its shell. Adding a site needs no
// changes here — only a new SITE_REGISTRY entry.
function SiteRoot({
  entry, page, pages, site, setSite, setPage,
}: {
  entry: SiteConfig;
  page: Page; pages: Page[]; site: Site;
  setSite: (s: Site) => void; setPage: (p: Page) => void;
}) {
  const Provider = entry.provider;
  return (
    <ErrorShell>
      <Provider>
        <SiteShell entry={entry} site={site} page={page} pages={pages} setSite={setSite} setPage={setPage} />
      </Provider>
    </ErrorShell>
  );
}

// A JSON-backed site (sites/jsonSites): no DB provider, no page nav, no
// refresh indicator. Not in SITE_REGISTRY.
function JsonSiteRoot({
  site, setSite, setPage, Page: PageComponent,
}: {
  site: Site; setSite: (s: Site) => void; setPage: (p: Page) => void;
  Page: React.ComponentType;
}) {
  return (
    <>
      <SiteHeader
        site={site} page="daily" pages={[]}
        onSiteChange={setSite} onPageChange={setPage}
        lastRefreshed={null} refreshCount={0}
        onRefresh={() => {}} isLoading={false}
        refreshIntervalMs={0} showRefresh={false}
      />
      <PageShell>
        <PageComponent />
      </PageShell>
    </>
  );
}

function AppInner() {
  const { theme: t } = useTheme();
  const routeValue = useAppRoute();
  const { route, goSite, setSite, setPage, pagesFor } = routeValue;
  const site = route.kind === "site" ? route.site : "sbs";
  const page = route.kind === "site" ? route.page : "daily";
  const pages = pagesFor(site);
  const siteEntry = route.kind === "site" ? SITE_REGISTRY[route.site] : undefined;
  const jsonPage = route.kind === "site" ? JSON_SITE_PAGES[route.site] : undefined;

  return (
    <RouteProvider value={routeValue}>
      <ShareParamsProvider>
      <ChartPinProvider>
      <div style={{ minHeight: "100vh", background: t.bg }}>
        {route.kind === "home" && (
          <ErrorShell>
            <Suspense fallback={<PageShell><LoadingScreen message="Loading page..." /></PageShell>}>
              <HomePage onGoToSite={(s) => goSite(s)} />
            </Suspense>
          </ErrorShell>
        )}
        {route.kind === "site" && siteEntry && (
          <SiteRoot
            entry={siteEntry} site={site} page={page} pages={pages}
            setSite={setSite} setPage={setPage}
          />
        )}
        {jsonPage && (
          <ErrorShell>
            <JsonSiteRoot site={site} setSite={setSite} setPage={setPage} Page={jsonPage} />
          </ErrorShell>
        )}
        {route.kind === "special" && (
          <ErrorShell>
            {/* The compare table can put any SBS sub-unit in a column, so the
                units DB is mounted here too — unlike the SBS site, where it is
                gated to the monthly page (see SbsProviders). Both hooks share a
                module-scope cache, so arriving here from that page reuses the
                already-loaded Database. */}
            <SbsDatabaseProvider>
              <SbsUnitsDatabaseProvider>
              <SbuAlfaDatabaseProvider>
                <RubikonDatabaseProvider>
                  <SpecialViewHeader />
                  <PageShell>
                    <ComparePage
                      preset={route.view === "sbs-vs-sbu-alfa" ? "sbs-vs-sbu-alfa" : undefined}
                    />
                  </PageShell>
                </RubikonDatabaseProvider>
              </SbuAlfaDatabaseProvider>
              </SbsUnitsDatabaseProvider>
            </SbsDatabaseProvider>
          </ErrorShell>
        )}
        <ChartSheet />
      </div>
      </ChartPinProvider>
      </ShareParamsProvider>
    </RouteProvider>
  );
}

export default function App() {
  return (
    <ThemeProvider>
      <StatScopeProvider>
        <AppInner />
      </StatScopeProvider>
    </ThemeProvider>
  );
}
