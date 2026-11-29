/* What a card looks like when this version can't draw it: a link to where it lives. Used for a
   type the registry doesn't know, one the API can't build yet, and data that doesn't have its
   card's shape. */

import { Card } from "@/ui/Card";
import { Icon } from "@/ui/Icon";
import { Link } from "@/ui/Link";

import { unknownCardHref } from "./shapes";
import type { CardProps } from "./types";

const TYPE_NAMES: Record<string, string> = {
  needs: "Needs you",
  stats: "Pipeline",
};

export function UnknownCard({ card }: Pick<CardProps, "card">) {
  const name = TYPE_NAMES[card.type] ?? card.type ?? "Card";
  const href = unknownCardHref(card.ref);
  return (
    <Card label={name} data-card="unknown">
      <div className="flex items-center gap-2 px-4 py-3 text-[13.5px] text-mute">
        <Icon name="layers" size={15} />
        {href ? (
          <Link to={href} className="font-medium text-acc underline underline-offset-[3px]">
            {name}
          </Link>
        ) : (
          <span className="font-medium text-ink">{name}</span>
        )}
        <span>This card can't be shown here yet.</span>
      </div>
    </Card>
  );
}
