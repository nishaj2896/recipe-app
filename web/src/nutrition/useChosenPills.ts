import { useMemo } from "react";

import { useDevice } from "../store/device";
import { chosenPills } from "./pills";

/** The pill labels the user's food rules ask for, kept stable between renders. */
export function useChosenPills(): ReadonlySet<string> {
  const highProteinOnly = useDevice((s) => s.highProteinOnly);
  const highFibreOnly = useDevice((s) => s.highFibreOnly);
  const avoidAllergens = useDevice((s) => s.avoidAllergens);
  return useMemo(
    () => chosenPills({ highProteinOnly, highFibreOnly, avoidAllergens }),
    [highProteinOnly, highFibreOnly, avoidAllergens],
  );
}
