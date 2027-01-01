import { lazy, Suspense } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AuthProvider } from "../auth/AuthContext";
import { RequireAuth } from "../auth/RequireAuth";
import { LoaderOne } from "../components/ui/loader";
import { PublicLayout } from "../layouts/PublicLayout";
import { HomePage } from "../pages/HomePage";
import { PwaControls } from "../pwa/PwaControls";
import { CommandPaletteProvider } from "../ui/CommandPaletteProvider";
import { ErrorBoundary } from "../ui/ErrorBoundary";
import { ToastProvider } from "../ui/ToastProvider";

// Route-level code splitting: every screen behind the landing route loads
// on demand, so first paint never pays for admin or TinyASR code. TinyASR's
// inference runtime is loaded lazily by its own hook, far below the route
// boundary — see src/tinyasr/.
const FeaturesPage = lazy(() =>
  import("../pages/InformationPages").then((m) => ({ default: m.FeaturesPage })),
);
const PricingPage = lazy(() =>
  import("../pages/InformationPages").then((m) => ({ default: m.PricingPage })),
);
const FaqPage = lazy(() =>
  import("../pages/InformationPages").then((m) => ({ default: m.FaqPage })),
);
const NotFoundPage = lazy(() =>
  import("../pages/InformationPages").then((m) => ({ default: m.NotFoundPage })),
);
const MaintenancePage = lazy(() =>
  import("../pages/MaintenancePage").then((m) => ({ default: m.MaintenancePage })),
);
const CheckoutPage = lazy(() =>
  import("../pages/CheckoutPage").then((m) => ({ default: m.CheckoutPage })),
);
const BlogIndex = lazy(() =>
  import("../pages/BlogPages").then((m) => ({ default: m.BlogIndex })),
);
const BlogArticle = lazy(() =>
  import("../pages/BlogPages").then((m) => ({ default: m.BlogArticle })),
);
const LoginPage = lazy(() =>
  import("../pages/auth/AuthPages").then((m) => ({ default: m.LoginPage })),
);
const RegisterPage = lazy(() =>
  import("../pages/auth/AuthPages").then((m) => ({ default: m.RegisterPage })),
);
const RecoveryPage = lazy(() =>
  import("../pages/auth/AuthPages").then((m) => ({ default: m.RecoveryPage })),
);

const AppLayout = lazy(() =>
  import("../pages/app/AppLayout").then((m) => ({ default: m.AppLayout })),
);
const DashboardPage = lazy(() =>
  import("../pages/app/DashboardPage").then((m) => ({ default: m.DashboardPage })),
);
const LibraryPage = lazy(() =>
  import("../pages/app/StudyPages").then((m) => ({ default: m.LibraryPage })),
);
const BookletEditorPage = lazy(() =>
  import("../pages/app/StudyPages").then((m) => ({ default: m.BookletEditorPage })),
);
const BookletStudioPage = lazy(() =>
  import("../pages/app/StudyPages").then((m) => ({ default: m.BookletStudioPage })),
);
const ExplorePage = lazy(() =>
  import("../pages/app/StudyPages").then((m) => ({ default: m.ExplorePage })),
);
const WalletPage = lazy(() =>
  import("../pages/app/WalletPage").then((m) => ({ default: m.WalletPage })),
);
const RewardsPage = lazy(() =>
  import("../pages/app/RewardsPage").then((m) => ({ default: m.RewardsPage })),
);
const AiPage = lazy(() =>
  import("../pages/app/AiPage").then((m) => ({ default: m.AiPage })),
);
const ReferralsPage = lazy(() =>
  import("../pages/app/ReferralsPage").then((m) => ({ default: m.ReferralsPage })),
);
const ProfilePage = lazy(() =>
  import("../pages/app/ProfilePage").then((m) => ({ default: m.ProfilePage })),
);

const TinyAsrTranscribePage = lazy(() =>
  import("../features/tinyasr/TinyAsrTranscribePage").then((m) => ({
    default: m.TinyAsrTranscribePage,
  })),
);
const TinyAsrModelsPage = lazy(() =>
  import("../features/tinyasr/TinyAsrModelsPage").then((m) => ({
    default: m.TinyAsrModelsPage,
  })),
);

const AdminLayout = lazy(() =>
  import("../pages/admin/AdminLayout").then((m) => ({ default: m.AdminLayout })),
);
const AdminPage = lazy(() =>
  import("../pages/admin/AdminPage").then((m) => ({ default: m.AdminPage })),
);
const AdminOverviewPage = lazy(() =>
  import("../pages/admin/AdminOverviewPage").then((m) => ({ default: m.AdminOverviewPage })),
);
const AdminUsersPage = lazy(() =>
  import("../pages/admin/AdminUsersPage").then((m) => ({ default: m.AdminUsersPage })),
);
const AdminJobsPage = lazy(() =>
  import("../pages/admin/AdminJobsPage").then((m) => ({ default: m.AdminJobsPage })),
);
const AdminPaymentsPage = lazy(() =>
  import("../pages/admin/AdminPaymentsPage").then((m) => ({ default: m.AdminPaymentsPage })),
);
const AdminCreditsPage = lazy(() =>
  import("../pages/admin/AdminCreditsPage").then((m) => ({ default: m.AdminCreditsPage })),
);
const AdminBlogListPage = lazy(() =>
  import("../pages/admin/AdminBlogListPage").then((m) => ({ default: m.AdminBlogListPage })),
);
const AdminBlogEditorPage = lazy(() =>
  import("../pages/admin/AdminBlogEditorPage").then((m) => ({ default: m.AdminBlogEditorPage })),
);
const AdminReportsPage = lazy(() =>
  import("../pages/admin/AdminReportsPage").then((m) => ({ default: m.AdminReportsPage })),
);
const AdminStatusPage = lazy(() =>
  import("../pages/admin/AdminStatusPage").then((m) => ({ default: m.AdminStatusPage })),
);
const AdminAuditPage = lazy(() =>
  import("../pages/admin/AdminAuditPage").then((m) => ({ default: m.AdminAuditPage })),
);

function RouteFallback() {
  return (
    <div
      className="gamas-route-loader"
      role="status"
      aria-busy="true"
      aria-live="polite"
      aria-label="در حال بارگذاری"
    >
      <LoaderOne />
      <span className="gamas-route-loader-label">در حال بارگذاری…</span>
    </div>
  );
}

/**
 * The standalone web application: public site, web session identity screens,
 * the authenticated workspace and admin moderation. Private routes sit behind
 * `RequireAuth`; the backend remains the authority on every permission.
 */
export function WebApp() {
  return (
    <ErrorBoundary scope="app">
      <AuthProvider>
        <ToastProvider>
        <BrowserRouter>
          <CommandPaletteProvider>
            <ErrorBoundary scope="route">
              <Suspense fallback={<RouteFallback />}>
            <Routes>
              <Route element={<PublicLayout />}>
                <Route index element={<HomePage />} />
                <Route path="en" element={<HomePage />} />
                <Route path="features" element={<FeaturesPage />} />
                <Route path="pricing" element={<PricingPage />} />
                <Route path="faq" element={<FaqPage />} />
                <Route path="blog" element={<BlogIndex />} />
                <Route path="blog/:slug" element={<BlogArticle />} />
                {/* Public/local route remains available offline when server auth cannot restore. */}
                <Route path="transcribe" element={<div className="site-container page-section tool-page"><TinyAsrTranscribePage /></div>} />
                <Route path="transcribe/models" element={<div className="site-container page-section tool-page"><TinyAsrModelsPage /></div>} />
                <Route path="login" element={<LoginPage />} />
                <Route path="register" element={<RegisterPage />} />
                <Route path="recovery" element={<RecoveryPage />} />
                <Route path="*" element={<NotFoundPage />} />
              </Route>

              <Route
                path="/app"
                element={
                  <RequireAuth>
                    <AppLayout />
                  </RequireAuth>
                }
              >
                <Route index element={<DashboardPage />} />
                <Route path="library" element={<LibraryPage />} />
                <Route path="review" element={<AiPage initialTab="review" />} />
                <Route path="booklets/:packId" element={<BookletStudioPage />} />
                <Route path="booklets/:packId/edit" element={<BookletEditorPage />} />
                <Route path="explore" element={<ExplorePage />} />
                <Route path="media" element={<AiPage initialTab="media" />} />
                <Route path="tinyasr" element={<AiPage initialTab="tinyasr" />} />
                <Route path="tinyasr-models" element={<TinyAsrModelsPage />} />
                <Route path="wallet" element={<WalletPage />} />
                <Route path="rewards" element={<RewardsPage />} />
                <Route path="referrals" element={<ReferralsPage />} />
                <Route path="ai" element={<AiPage />} />
                <Route path="profile" element={<ProfilePage />} />
              </Route>

              <Route path="/maintenance" element={<MaintenancePage />} />
              <Route path="/checkout" element={<CheckoutPage />} />
              <Route path="/dashboard" element={<Navigate to="/app" replace />} />
              <Route path="/dashboard/*" element={<Navigate to="/app" replace />} />

              {/* Administrative dashboard: the guard only renders the shell for
                  admin sessions — every API call inside re-checks the role. */}
              <Route
                path="/admin"
                element={
                  <RequireAuth adminOnly>
                    <AdminLayout />
                  </RequireAuth>
                }
              >
                <Route index element={<AdminOverviewPage />} />
                <Route path="users" element={<AdminUsersPage />} />
                <Route path="jobs" element={<AdminJobsPage />} />
                <Route path="payments" element={<AdminPaymentsPage />} />
                <Route path="credits" element={<AdminCreditsPage />} />
                <Route path="blog" element={<AdminBlogListPage />} />
                <Route path="blog/new" element={<AdminBlogEditorPage />} />
                <Route path="blog/:id" element={<AdminBlogEditorPage />} />
                <Route path="explore" element={<AdminPage />} />
                <Route path="reports" element={<AdminReportsPage />} />
                <Route path="status" element={<AdminStatusPage />} />
                <Route path="audit" element={<AdminAuditPage />} />
                <Route path="*" element={<AdminOverviewPage />} />
              </Route>
            </Routes>
              </Suspense>
            </ErrorBoundary>
            <PwaControls />
          </CommandPaletteProvider>
        </BrowserRouter>
        </ToastProvider>
      </AuthProvider>
    </ErrorBoundary>
  );
}
