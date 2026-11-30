/** Mounts a component inside the real console providers (no API calls needed). */
import type { ReactNode } from "react";

import { type Rendered, renderWithProviders } from "../utils";

export function mount(element: ReactNode): Rendered {
  return renderWithProviders(element);
}
