import { beforeEach, describe, expect, it } from 'vitest'

import type { Annotation } from '../api/annotation'
import type { PageResponse } from '../api/types'
import { initialState, useAppStore } from '../state/store'
import { certainty, labelCertainty, nextToReview, placeOf, reviewOrder } from './review'

const IDS = ['Form', 'Component']

/** A suggested element whose two labels have these confidences (null: label missing). */
function suggestion(id: string, form: number | null, component: number | null): Annotation {
  const given = Object.entries({ Form: form, Component: component }).filter(([, c]) => c !== null)
  return {
    id,
    kind: 'element',
    bbox: [0, 0, 10, 10],
    source: 'dom',
    status: 'suggested',
    labels: Object.fromEntries(given.map(([a]) => [a, 'X'])),
    label_sources: Object.fromEntries(given.map(([a]) => [a, 'dom'])),
    confidence: Object.fromEntries(given.map(([a, c]) => [a, c as number])),
  }
}

const mine: Annotation = {
  id: 'mine',
  kind: 'element',
  bbox: [0, 0, 10, 10],
  source: 'human',
  status: 'accepted',
  labels: {},
}
// In order: missing (0), low (0.4), low2 (0.4), high (0.85)
const BOXES = [
  suggestion('high', 0.9, 0.85),
  suggestion('low', 0.9, 0.4),
  mine,
  suggestion('low2', 0.4, 0.75),
  suggestion('missing', 0.9, null),
]

describe('review order (4.5)', () => {
  it('a box is as sure as its least sure label; a missing one counts as 0', () => {
    expect(BOXES.map((b) => certainty(b, IDS))).toEqual([0.85, 0.4, 0, 0.4, 0])
    const fixed = { ...suggestion('x', 0.4, 0.6), label_sources: { Form: 'human' as const, Component: 'dom' as const } }
    expect(certainty(fixed, IDS)).toBe(0.6)
    expect(labelCertainty(fixed, 'Form')).toBeNull()
  })

  it('a section only counts the attribute it carries', () => {
    const section: Annotation = { ...suggestion('s', null, 0.7), kind: 'section' }
    expect(certainty(section, IDS)).toBe(0.7)
  })

  it('goes from least to most sure, ties in file order, suggestions only', () => {
    expect(reviewOrder(BOXES, IDS).map((p) => p.id)).toEqual(['missing', 'low', 'low2', 'high'])
  })

  it('steps forwards and backwards, and wraps around', () => {
    const go = (id: string | null, d: 1 | -1) =>
      nextToReview(BOXES, IDS, id ? placeOf(BOXES, IDS, id) : null, d)?.id
    expect([go(null, 1), go('missing', 1), go('low', 1), go('high', 1)]).toEqual([
      'missing', 'low', 'low2', 'missing',
    ])
    expect([go(null, -1), go('missing', -1), go('low2', -1)]).toEqual(['high', 'high', 'low'])
    expect(nextToReview([mine], IDS, null)).toBeNull()
  })
})

describe('accepting and rejecting (4.5)', () => {
  const store = () => useAppStore.getState()
  const status = (id: string) =>
    store().page!.annotations.annotations.find((b) => b.id === id)?.status

  beforeEach(() => {
    useAppStore.setState(initialState)
    const page: PageResponse = {
      project: 'demo',
      etag: '"v1"',
      has_dom: true,
      strips: { height: 2048, count: 1 },
      annotations: {
        schema_version: '1.0',
        taxonomy: { id: 'web-ui', version: '1.0' },
        page: { id: 'p', image: 'page.png', width: 1920, height: 2000 },
        annotations: BOXES,
      },
    }
    store().pageLoaded('p', page)
  })

  it('walks through the page: start, accept, skip, reject', () => {
    store().acceptAndNext(IDS) // nothing selected: go to the least sure, accept nothing
    expect(store().selectedIds).toEqual(['missing'])
    expect(status('missing')).toBe('suggested')
    store().acceptAndNext(IDS)
    expect(status('missing')).toBe('accepted')
    expect(store().selectedIds).toEqual(['low'])
    expect(store().focus?.id).toBe('low')
    store().stepReview(IDS, 1) // skip it
    expect(store().selectedIds).toEqual(['low2'])
    store().rejectAndNext(IDS)
    expect(status('low2')).toBe('rejected')
    expect(store().selectedIds).toEqual(['high'])
    store().acceptAndNext(IDS) // wraps around to the skipped one
    expect(store().selectedIds).toEqual(['low'])
    expect(store().notice).toBeNull()
    store().acceptAndNext(IDS)
    expect(store().selectedIds).toEqual([])
    expect(store().notice).toMatch(/all suggestions/i)
    expect(store().page!.annotations.history?.actions).toBe(4) // stepping isn't an action
  })

  it('keeps the labels, their sources and the box source; one undo step each', () => {
    store().select(['high'])
    store().acceptAndNext(IDS)
    const box = store().page!.annotations.annotations[0]
    expect(box).toMatchObject({ status: 'accepted', source: 'dom', labels: BOXES[0].labels })
    expect(box.label_sources).toEqual(BOXES[0].label_sources)
    expect(box.updated_at).toBeTruthy()
    store().undo()
    expect(status('high')).toBe('suggested')
  })

  it('fixing a label counts as the review, and Enter goes on from there', () => {
    store().stepReview(IDS, 1)
    store().stepReview(IDS, 1)
    expect(store().selectedIds).toEqual(['low'])
    store().setLabel('Component', 'Card')
    expect(status('low')).toBe('edited')
    store().acceptAndNext(IDS)
    expect(status('low')).toBe('edited')
    expect(store().selectedIds).toEqual(['low2']) // not back to the skipped 'missing'
  })

  it('accepts a whole selection at once, and never touches your own boxes', () => {
    store().select(['low', 'low2', 'mine'])
    store().acceptAndNext(IDS)
    expect(['low', 'low2', 'mine'].map(status)).toEqual(['accepted', 'accepted', 'accepted'])
    expect(store().page!.annotations.annotations[2]).toEqual(mine)
    expect(store().rejectAndNext(IDS)).toBe(true)
    store().select(['mine'])
    expect(store().rejectAndNext(IDS)).toBe(false) // the caller deletes it instead
    expect(status('mine')).toBe('accepted')
  })
})
