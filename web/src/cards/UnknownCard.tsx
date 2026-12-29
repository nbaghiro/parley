/* What a card looks like when it can't be drawn here (the API can't build its type yet, or this
   bundle predates the type): a link to where it lives. */

import { Card } from "@/ui/Card";
import { Icon } from "@/ui/Icon";
import { Link } from "@/ui/Link";

const TYPE_NAMES: Partial<Record<string, string>> = {
    needs: "Needs you",
    stats: "Pipeline",
};

/** The search the card belongs to, when its ref names one. */
function hrefOf(ref: string): string | null {
    const [kind, id] = ref.split(":");
    if (kind === "search" && id) return `/searches/${encodeURIComponent(id)}`;
    return null;
}

export function UnknownCard({ cardType, cardRef }: { cardType: string; cardRef: string }) {
    const name = TYPE_NAMES[cardType] ?? cardType;
    const href = hrefOf(cardRef);
    return (
        <Card label={name} data-card="unknown">
            <div className="flex items-center gap-2 px-4 py-3 text-[13.5px] text-mute">
                <Icon name="layers" size={15} />
                {href ? (
                    <Link
                        to={href}
                        className="font-medium text-acc underline underline-offset-[3px]"
                    >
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
