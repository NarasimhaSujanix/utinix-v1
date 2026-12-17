import { QueryClient } from "@tanstack/react-query";
import { jobs } from "@/lib/jobs";

export const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: true } },
});

// A finished command usually changed what is running: refresh what every page shows.
jobs.onFinish(() => {
  void queryClient.invalidateQueries({ queryKey: ["overview"] });
  void queryClient.invalidateQueries({ queryKey: ["jobs"] });
  void queryClient.invalidateQueries({ queryKey: ["models"] });
  void queryClient.invalidateQueries({ queryKey: ["data"] });
});
