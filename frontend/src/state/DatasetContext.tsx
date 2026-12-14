import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api } from "../api/client";
import type { Dataset, Filters } from "../api/types";

const KEY = "kotan.activeDataset";

interface Handoff {
  filters: Filters;
  currentFloor?: number;
  treatmentFloor?: number;
}

interface Ctx {
  datasets: Dataset[];
  active: Dataset | null;
  loading: boolean;
  error: string | null;
  setActive: (id: string | null) => void;
  refresh: () => Promise<Dataset[]>;
  /** Segment handed from one page to another (inventory → simulator → experiments). */
  handoff: Handoff | null;
  setHandoff: (h: Handoff | null) => void;
}

const DatasetContext = createContext<Ctx | null>(null);

export function DatasetProvider({ children }: { children: ReactNode }) {
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  const [activeId, setActiveId] = useState<string | null>(() => localStorage.getItem(KEY));
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [handoff, setHandoff] = useState<Handoff | null>(null);

  const refresh = useCallback(async () => {
    try {
      const list = await api.datasets();
      setDatasets(list);
      setError(null);
      return list;
    } catch (e) {
      setError((e as Error).message);
      return [];
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const setActive = useCallback((id: string | null) => {
    setActiveId(id);
    setHandoff(null);
    if (id) localStorage.setItem(KEY, id);
    else localStorage.removeItem(KEY);
  }, []);

  // Never silently switch to another dataset: only fall back when nothing is selected
  // or the selected dataset no longer exists.
  const active = useMemo(() => {
    const found = datasets.find((d) => d.dataset_id === activeId);
    return found ?? null;
  }, [datasets, activeId]);

  useEffect(() => {
    if (!loading && datasets.length && !active) setActive(datasets[0].dataset_id);
  }, [loading, datasets, active, setActive]);

  const value = useMemo(
    () => ({ datasets, active, loading, error, setActive, refresh, handoff, setHandoff }),
    [datasets, active, loading, error, setActive, refresh, handoff],
  );
  return <DatasetContext.Provider value={value}>{children}</DatasetContext.Provider>;
}

export function useDatasets(): Ctx {
  const ctx = useContext(DatasetContext);
  if (!ctx) throw new Error("useDatasets must be used inside DatasetProvider");
  return ctx;
}
