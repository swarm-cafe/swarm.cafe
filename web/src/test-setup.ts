import { cleanup } from '@testing-library/react'
import { afterEach } from 'vitest'

afterEach(cleanup)

// what a browser has and jsdom doesn't
Object.assign(globalThis, {
  ResizeObserver: class { observe() {} disconnect() {} },
  matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {} }),
})
if (typeof document !== 'undefined') Object.assign(document, { fonts: { get ready() { return Promise.resolve(this) } } })
if (typeof Range !== 'undefined') { // some tests are without a page
  Range.prototype.getClientRects = () => [] as unknown as DOMRectList
  Range.prototype.getBoundingClientRect = () => new DOMRect()
}
