import "@fontsource-variable/inter";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { retryDelay, shouldRetry } from "./api/client";
import { App } from "./App";
import { AuthProvider } from "./auth";
import { ErrorBoundary } from "./components/errors";
import { ToastProvider } from "./components/overlays";
import "./styles/tokens.css";
import "./styles/base.css";
import "./styles/layout.css";
import "./styles/components.css";

// Server state lives in TanStack Query (cached, refetched on focus); UI state stays in components.
// Reads retry transient failures (network, 5xx, 429 after Retry-After); writes never retry by
// themselves: a person decides, and the same submission keeps its idempotency key.
const client = new QueryClient({
  defaultOptions: {
    queries: { staleTime: 10_000, retry: shouldRetry, retryDelay },
    mutations: { retry: false },
  },
});

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ErrorBoundary>
      <QueryClientProvider client={client}>
        <BrowserRouter>
          <ToastProvider>
            <AuthProvider>
              <App />
            </AuthProvider>
          </ToastProvider>
        </BrowserRouter>
      </QueryClientProvider>
    </ErrorBoundary>
  </StrictMode>,
);
