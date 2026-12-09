import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState } from "react";
import { BrowserRouter, Route, Routes } from "react-router";

import { Compare } from "./Compare";
import { Layout } from "./Layout";
import { RecipeDetail } from "./RecipeDetail";
import { RecipeList } from "./RecipeList";

export function App({ client }: { client?: QueryClient }) {
  const [queryClient] = useState(
    () =>
      client ??
      new QueryClient({
        defaultOptions: { queries: { retry: 1, staleTime: 30_000 } },
      }),
  );
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <Routes>
          <Route element={<Layout />}>
            <Route index element={<RecipeList />} />
            <Route path="recipes/:id" element={<RecipeDetail />} />
            <Route path="recipes/:id/compare" element={<Compare />} />
            <Route path="*" element={<p className="empty">This page doesn’t exist.</p>} />
          </Route>
        </Routes>
      </BrowserRouter>
    </QueryClientProvider>
  );
}
