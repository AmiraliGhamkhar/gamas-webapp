import { BrowserRouter, Route, Routes } from "react-router-dom";
import { PublicLayout } from "../layouts/PublicLayout";
import { HomePage } from "../pages/HomePage";
import { BlogArticle, BlogIndex } from "../pages/BlogPages";
import { FaqPage, FeaturesPage, NotFoundPage, PricingPage, UnavailablePage } from "../pages/InformationPages";

/** Fail closed until the backend implements independent sessions and roles. */
export function WebApp() {
  return <BrowserRouter><Routes><Route element={<PublicLayout />}>
    <Route index element={<HomePage />} /><Route path="en" element={<HomePage />} />
    <Route path="features" element={<FeaturesPage />} /><Route path="pricing" element={<PricingPage />} /><Route path="faq" element={<FaqPage />} />
    <Route path="blog" element={<BlogIndex />} /><Route path="blog/:slug" element={<BlogArticle />} />
    <Route path="login" element={<UnavailablePage title="ورود به گاماس" />} /><Route path="register" element={<UnavailablePage title="ایجاد حساب" />} /><Route path="recovery" element={<UnavailablePage title="بازیابی حساب" />} />
    <Route path="app/*" element={<UnavailablePage title="فضای کار" />} /><Route path="dashboard/*" element={<UnavailablePage title="داشبورد" />} /><Route path="admin/*" element={<UnavailablePage title="مدیریت" />} />
    <Route path="*" element={<NotFoundPage />} />
  </Route></Routes></BrowserRouter>;
}
