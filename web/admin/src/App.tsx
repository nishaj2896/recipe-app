import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState } from "react";
import { BrowserRouter, Route, Routes } from "react-router";

import { AuditLog } from "./AuditLog";
import { ChangesetDetail } from "./ChangesetDetail";
import { Changesets } from "./Changesets";
import { Compare } from "./Compare";
import { Editor } from "./Editor";
import { IngredientEditor } from "./IngredientEditor";
import { IngredientList } from "./IngredientList";
import { Layout } from "./Layout";
import { PublishLog } from "./PublishLog";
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
            <Route path="recipes/:id/edit" element={<Editor />} />
            <Route path="ingredients" element={<IngredientList />} />
            <Route path="ingredients/:id" element={<IngredientEditor />} />
            <Route path="changesets" element={<Changesets />} />
            <Route path="changesets/:id" element={<ChangesetDetail />} />
            <Route path="publish-log" element={<PublishLog />} />
            <Route path="audit-log" element={<AuditLog />} />
            <Route path="*" element={<p className="empty">This page doesn’t exist.</p>} />
          </Route>
        </Routes>
      </BrowserRouter>
    </QueryClientProvider>
  );
}
