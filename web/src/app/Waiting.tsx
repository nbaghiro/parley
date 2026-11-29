/* What's waiting on the recruiter for one candidate, under their messages in the conversation
   view and the candidate sheet: the reply card for their latest reply, then any drafts still
   waiting, leaving out the answer the reply card already shows. */

import { ThreadCard } from "@/cards/registry";
import { replyKey, toReplyData } from "@/cards/reply";
import type { Message } from "@/lib/api/conversation";
import { useCard } from "@/lib/cards";
import { latestReply, otherDrafts } from "@/lib/letters";

export function Waiting({ messages }: { messages: Message[] }) {
  const latest = latestReply(messages);
  if (!latest) {
    const drafts = otherDrafts(messages, null);
    return drafts.length ? <Drafts drafts={drafts} /> : null;
  }
  return <OpenReply key={latest.id} messages={messages} latest={latest} />;
}

function OpenReply({ messages, latest }: { messages: Message[]; latest: Message }) {
  const { state } = useCard(replyKey(latest.id));
  const answerId = state.status === "ready" ? toReplyData(state.card.data, state.card.ref).answer?.messageId || null : null;
  const drafts = otherDrafts(messages, answerId);
  return (
    <section aria-label="Waiting on you" className="mt-4">
      {/* A reply the API has no card for (an older one) shows only as a message. */}
      {state.status === "missing" ? null : <ThreadCard type="reply" cardRef={`message:${latest.id}`} />}
      {drafts.length ? <Drafts drafts={drafts} /> : null}
    </section>
  );
}

function Drafts({ drafts }: { drafts: Message[] }) {
  return (
    <div aria-label="Drafts" role="group">
      {drafts.map((m) => (
        <ThreadCard key={m.id} type="draft" cardRef={`message:${m.id}`} />
      ))}
    </div>
  );
}
