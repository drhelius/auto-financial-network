import { useSearchParams } from "react-router-dom";

export function useWhy(): [string | null, (id: string | null) => void] {
  const [params, setParams] = useSearchParams();
  const open = (id: string | null) => setParams((p) => {
    const n = new URLSearchParams(p);
    if (id) n.set("why", id); else n.delete("why");
    return n;
  }, { replace: false });
  return [params.get("why"), open];
}
