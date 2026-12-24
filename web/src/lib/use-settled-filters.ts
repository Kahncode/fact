import type { TaskFilters } from "@/api/task-list-queries";
import { listFilters, type TasksSearch } from "@/lib/tasks-search";
import { useSettled } from "@/lib/use-settled";

/** The filters a paged view asks the API for: the search text once typing stopped, every other filter at once. */
export function useSettledFilters(search: TasksSearch, finished = false): TaskFilters {
  const text = useSettled(search.text);
  return listFilters({ ...search, text }, finished);
}
