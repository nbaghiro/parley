/* /searches/:id until the search conversation arrives in M2: the search's name and status from
   the sidebar list, so a recruiter who lands here after signing in sees which search it is. */

import { useSearches } from "@/lib/searches";
import { Link } from "@/ui/Link";
import { NotYet } from "@/screens/NotYet";

const STATUS: Record<string, string> = {
  draft: "Draft. The plan hasn't been started.",
  live: "Live.",
  paused: "Paused.",
  closed: "Closed.",
};

export function SearchPlaceholder({ id }: { id: string }) {
  const { status, searches } = useSearches();
  const search = searches.find((s) => s.id === id);

  if (!search && status === "loading") {
    return (
      <NotYet title="Search">
        <p aria-busy="true">Loading the search.</p>
      </NotYet>
    );
  }
  if (!search) {
    return (
      <NotYet title="Search not found">
        <p>
          {status === "failed"
            ? "Your searches couldn't be loaded. Check your connection and reload the page."
            : "There's no search at this address. It may have been deleted, or it belongs to another account."}
        </p>
        <p>
          <Link to="/" className="font-medium text-ink underline underline-offset-[3px]">
            Go to Today
          </Link>
        </p>
      </NotYet>
    );
  }
  return (
    <NotYet title={search.title}>
      <p>{STATUS[search.status] ?? ""}</p>
      <p>
        The conversation for this search, with its plan and candidates, isn't available yet. It arrives with the next
        part of Parley.
      </p>
    </NotYet>
  );
}
