import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "@fontsource-variable/vazirmatn";
import "./index.css";
import "./styles/website.css";
import { WebApp } from "./app/WebApp";

createRoot(document.getElementById("root")!).render(
  <StrictMode><WebApp /></StrictMode>,
);
