import { renderToStaticMarkup } from 'react-dom/server'
import { expect, it, vi } from 'vitest'
import RunActions from './RunActions'

const props = { busy: false, running: false, pending: false, reviewOnlyRunning: false,
  canReviewOnly: true, onReviewOnly: vi.fn() }

it('places review-only action beside full run without submitting the full-run form', () => {
  const html = renderToStaticMarkup(<RunActions {...props} />)
  expect(html).toMatch(/type="submit"[^>]*>.*Run<\/button>/)
  expect(html).toMatch(/type="button"[^>]*>.*Run reviews only<\/button>/)
  expect(html).toContain('do not regenerate answers')
  expect(html.match(/<button/g)).toHaveLength(2)
  expect(html).not.toContain('disabled')
})

it('hides review-only action when no saved-answer token is available', () => {
  const html = renderToStaticMarkup(<RunActions {...props} canReviewOnly={false} />)
  expect(html).not.toContain('Run reviews only')
  expect(html.match(/<button/g)).toHaveLength(1)
})

it('disables both actions during a review-only request', () => {
  const html = renderToStaticMarkup(<RunActions {...props} busy running reviewOnlyRunning />)
  expect(html.match(/disabled=""/g)).toHaveLength(2)
  expect(html).toContain('Running reviews…')
})
