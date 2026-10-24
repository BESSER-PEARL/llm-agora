import { Children, useEffect, useRef, type ComponentProps, type ReactElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import ReviewerRetryDialog from './ReviewerRetryDialog'

// Keep the existing Node test environment; the native dialog itself is checked in-browser.
vi.mock('react', async importOriginal => ({
  ...await importOriginal<typeof import('react')>(),
  useEffect: vi.fn(),
  useRef: vi.fn(() => ({ current: null })),
}))

beforeEach(() => vi.clearAllMocks())

describe('reviewer retry confirmation', () => {
  it.each([
    [1, '1 reviewer', 'an answer'],
    [3, '3 reviewers', 'answers'],
  ])('uses singular/plural wording for %i reviewers', (count, reviewers, answers) => {
    const html = renderToStaticMarkup(<ReviewerRetryDialog count={Number(count)} onDecision={() => {}} />)
    expect(html).toContain(`${reviewers} returned ${answers} that could not be validated. Would you like to ask them to try again using the required format?`)
    expect(html).toContain(`Retry ${reviewers}`)
    expect(html).toContain('Continue without retry')
  })

  it('labels the modal and makes continuing the default focused action', () => {
    const html = renderToStaticMarkup(<ReviewerRetryDialog count={2} onDecision={() => {}} />)
    expect(html).toContain('aria-labelledby="reviewer-retry-title"')
    expect(html).toContain('id="reviewer-retry-title"')
    expect(html).toContain('aria-describedby="reviewer-retry-description"')
    expect(html).toContain('id="reviewer-retry-description"')
    expect(html).toContain('aria-label="Close retry confirmation"')
    expect(html).toContain('method="dialog"')
    expect(html).toMatch(/value="continue" autofocus=""/)
    expect(html).not.toMatch(/value="retry" autofocus/)
  })

  it('opens with no retry authorization and only accepts the explicit retry result', () => {
    const modal = { open: false, returnValue: 'retry', showModal: vi.fn(), close: vi.fn() }
    const continueButton = { focus: vi.fn() }
    vi.mocked(useRef).mockReturnValueOnce({ current: modal as unknown as HTMLDialogElement })
      .mockReturnValueOnce({ current: continueButton as unknown as HTMLButtonElement })
    const onDecision = vi.fn()
    const element = ReviewerRetryDialog({ count: 2, onDecision })
    const props = element.props as ComponentProps<'dialog'>
    vi.mocked(useEffect).mock.calls.at(-1)![0]()
    expect(modal.returnValue).toBe('')
    expect(modal.showModal).toHaveBeenCalledOnce()
    expect(continueButton.focus).toHaveBeenCalledOnce()
    expect(onDecision).not.toHaveBeenCalled()

    for (const value of ['', 'continue', 'retry']) {
      modal.returnValue = value
      props.onClose!({ currentTarget: modal } as unknown as Parameters<NonNullable<typeof props.onClose>>[0])
    }
    expect(onDecision.mock.calls).toEqual([[false], [false], [true]])
  })

  it('treats Escape and the close control as continuing without retry', () => {
    const modal = { close: vi.fn() }
    vi.mocked(useRef).mockReturnValueOnce({ current: modal as unknown as HTMLDialogElement })
    const onDecision = vi.fn()
    const element = ReviewerRetryDialog({ count: 1, onDecision })
    const props = element.props as ComponentProps<'dialog'>
    const preventDefault = vi.fn()
    props.onCancel!({ currentTarget: modal, preventDefault } as unknown as Parameters<NonNullable<typeof props.onCancel>>[0])
    expect(preventDefault).toHaveBeenCalledOnce()
    expect(modal.close).toHaveBeenLastCalledWith('continue')

    const header = Children.toArray(props.children)[0] as ReactElement<ComponentProps<'div'>>
    const closeButton = Children.toArray(header.props.children)[1] as ReactElement<ComponentProps<'button'>>
    closeButton.props.onClick!({} as Parameters<NonNullable<typeof closeButton.props.onClick>>[0])
    expect(modal.close).toHaveBeenNthCalledWith(2, 'continue')
    expect(onDecision).not.toHaveBeenCalled()
  })
})
