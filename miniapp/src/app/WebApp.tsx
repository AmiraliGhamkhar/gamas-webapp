import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AuthProvider } from "../auth/AuthContext";
import { RequireAuth } from "../auth/RequireAuth";
import { PublicLayout } from "../layouts/PublicLayout";
import { HomePage } from "../pages/HomePage";
import { BlogArticle, BlogIndex } from "../pages/BlogPages";
import {
  FaqPage,
  FeaturesPage,
  NotFoundPage,
  PricingPage,
} from "../pages/InformationPages";
import {
  LoginPage,
  RecoveryPage,
  RegisterPage,
} from "../pages/auth/AuthPages";
import { AppLayout } from "../pages/app/AppLayout";
import { DashboardPage } from "../pages/app/DashboardPage";
import {
  ExplorePage,
  LibraryPage,
  ReviewPage,
} from "../pages/app/StudyPages";
import { WalletPage } from "../pages/app/WalletPage";
import { RewardsPage } from "../pages/app/RewardsPage";
import { ReferralsPage } from "../pages/app/ReferralsPage";
import { ProfilePage } from "../pages/app/ProfilePage";
import { AdminLayout } from "../pages/admin/AdminLayout";
import { AdminPage } from "../pages/admin/AdminPage";
import { AdminOverviewPage } from "../pages/admin/AdminOverviewPage";
import { AdminUsersPage } from "../pages/admin/AdminUsersPage";
import { AdminJobsPage } from "../pages/admin/AdminJobsPage";
import { AdminPaymentsPage } from "../pages/admin/AdminPaymentsPage";
import { AdminCreditsPage } from "../pages/admin/AdminCreditsPage";
import { AdminBlogListPage } from "../pages/admin/AdminBlogListPage";
import { AdminBlogEditorPage } from "../pages/admin/AdminBlogEditorPage";
import { AdminReportsPage } from "../pages/admin/AdminReportsPage";
import { AdminStatusPage } from "../pages/admin/AdminStatusPage";
import { AdminAuditPage } from "../pages/admin/AdminAuditPage";
import { TinyAsrTranscribePage } from "../features/tinyasr/TinyAsrTranscribePage";
import { TinyAsrModelsPage } from "../features/tinyasr/TinyAsrModelsPage";

/**
 * The standalone web application: public site, web session identity screens,
 * the authenticated workspace and admin moderation. Private routes sit behind
 * `RequireAuth`; the backend remains the authority on every permission.
 */
export function WebApp() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <Routes>
          <Route element={<PublicLayout />}>
            <Route index element={<HomePage />} />
            <Route path="en" element={<HomePage />} />
            <Route path="features" element={<FeaturesPage />} />
            <Route path="pricing" element={<PricingPage />} />
            <Route path="faq" element={<FaqPage />} />
            <Route path="blog" element={<BlogIndex />} />
            <Route path="blog/:slug" element={<BlogArticle />} />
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
            <Route path="review" element={<ReviewPage />} />
            <Route path="explore" element={<ExplorePage />} />
            <Route path="tinyasr" element={<TinyAsrTranscribePage />} />
            <Route path="tinyasr-models" element={<TinyAsrModelsPage />} />
            <Route path="wallet" element={<WalletPage />} />
            <Route path="rewards" element={<RewardsPage />} />
            <Route path="referrals" element={<ReferralsPage />} />
            <Route path="profile" element={<ProfilePage />} />
          </Route>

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
      </BrowserRouter>
    </AuthProvider>
  );
}
