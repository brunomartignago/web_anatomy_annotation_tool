// Review mode (4.5): the order suggestions are reviewed in, least sure first.
//
// A box is as sure as its least sure label. A label that is missing counts as 0; one that a
// person gave (or that came from a section or component box) counts as 1.

import type { Annotation } from '../api/annotation'
import { isContainer } from './inheritance'

const MACHINE = new Set(['dom', 'rule', 'prior', 'model', 'llm'])

export const isSuggested = (box: Annotation) => box.status === 'suggested'

/** How sure one label is, 0 to 1, or null for a label no suggester gave. */
export function labelCertainty(box: Annotation, attrId: string): number | null {
  if (!box.labels[attrId]) return null
  const source = box.label_sources?.[attrId]
  return source && MACHINE.has(source) ? (box.confidence?.[attrId] ?? 0) : null
}

/** How sure the whole box is: its least sure label. */
export function certainty(box: Annotation, attributeIds: string[]): number {
  // Section and component boxes only carry the attribute they pass on.
  const ids = isContainer(box) ? attributeIds.filter((id) => box.labels[id]) : attributeIds
  if (ids.length === 0) return 0
  return Math.min(...ids.map((id) => (box.labels[id] ? (labelCertainty(box, id) ?? 1) : 0)))
}

/** A place in the review order: certainty, then position in the file. */
export interface ReviewPlace {
  id: string
  certainty: number
  index: number
}

const before = (a: ReviewPlace, b: ReviewPlace) =>
  a.certainty - b.certainty || a.index - b.index

export function placeOf(
  boxes: Annotation[],
  attributeIds: string[],
  id: string,
): ReviewPlace | null {
  const index = boxes.findIndex((b) => b.id === id)
  return index < 0 ? null : { id, index, certainty: certainty(boxes[index], attributeIds) }
}

/** The boxes still waiting for review, least sure first. */
export function reviewOrder(boxes: Annotation[], attributeIds: string[]): ReviewPlace[] {
  return boxes
    .flatMap((box, index) =>
      isSuggested(box) ? [{ id: box.id, index, certainty: certainty(box, attributeIds) }] : [],
    )
    .sort(before)
}

/** The next (or previous) suggestion after `from`, wrapping around; from null, the first. */
export function nextToReview(
  boxes: Annotation[],
  attributeIds: string[],
  from: ReviewPlace | null,
  direction: 1 | -1 = 1,
): ReviewPlace | null {
  const order = reviewOrder(boxes, attributeIds)
  if (order.length === 0) return null
  if (!from) return direction === 1 ? order[0] : order[order.length - 1]
  const others = order.filter((p) => p.id !== from.id)
  if (others.length === 0) return order[0]
  if (direction === 1) return others.find((p) => before(p, from) > 0) ?? others[0]
  return others.findLast((p) => before(p, from) < 0) ?? others[others.length - 1]
}
