/* People across searches, one person's sheet and timeline, and the controls on one person in a
   search (pause, resume, send now, cancel, take over). */

import { api, type Schema } from "./client";
import { unwrap } from "./http";

export type PeopleRow = Schema<"PeopleRow">;
export type PeoplePage = Schema<"PeoplePage">;
export type PersonDetail = Schema<"PersonDetail">;
export type TimelineItem = Schema<"TimelineItem">;
export type Stage = PeopleRow["stage"];
export type CandidateAction = "pause" | "resume" | "send_now" | "cancel" | "take_over";

export function listPeople(
  query: { stage?: Stage[]; search?: string; q?: string; before?: string | null; limit?: number },
  signal?: AbortSignal,
): Promise<PeoplePage> {
  const { before, q, stage, ...rest } = query;
  const params = {
    ...rest,
    ...(before ? { before } : {}),
    ...(q && q.trim() ? { q: q.trim() } : {}),
    ...(stage && stage.length ? { stage } : {}),
  };
  return unwrap(api.GET("/api/people", { params: { query: params }, signal }));
}

export function getPerson(personId: string, signal?: AbortSignal): Promise<PersonDetail> {
  return unwrap(api.GET("/api/people/{person_id}", { params: { path: { person_id: personId } }, signal }));
}

/** Everything sent, received and scheduled with this person, across their searches. */
export function getTimeline(personId: string, signal?: AbortSignal): Promise<TimelineItem[]> {
  return unwrap(api.GET("/api/people/{person_id}/timeline", { params: { path: { person_id: personId } }, signal }));
}

export function neverContactPerson(personId: string): Promise<PersonDetail> {
  return unwrap(api.POST("/api/people/{person_id}/never-contact", { params: { path: { person_id: personId } } }));
}

export function candidateAction(candidateId: string, action: CandidateAction): Promise<Schema<"PersonCard">> {
  return unwrap(api.POST("/api/candidates/{candidate_id}/{action}", { params: { path: { candidate_id: candidateId, action } } }));
}
