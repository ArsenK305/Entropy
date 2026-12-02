import { readFileSync } from 'node:fs'
import postcss, { type AtRule, type Container, type Declaration, type Rule } from 'postcss'
import { describe, expect, it } from 'vitest'

const stylesheet = postcss.parse(readFileSync(new URL('./angel-paint.css', import.meta.url), 'utf8'))
const compactLayout: AtRule = (() => {
  const node = stylesheet.nodes.find((candidate): candidate is AtRule =>
    candidate.type === 'atrule'
      && candidate.params === '(max-width: 720px) and (max-height: 450px)'
  )
  if (!node) throw new Error('Compact mobile landscape rules are missing')
  return node
})()

function declarationIn(container: Container, selector: string, property: string): Declaration | undefined {
  const rule = container.nodes?.find((node): node is Rule =>
    node.type === 'rule' && node.selector === selector
  )
  return rule?.nodes?.find((node): node is Declaration =>
    node.type === 'decl' && node.prop === property
  )
}

function declaration(selector: string, property: string): Declaration | undefined {
  return declarationIn(compactLayout, selector, property)
}

const mobileLayout: AtRule = (() => {
  const node = stylesheet.nodes.find((candidate): candidate is AtRule =>
    candidate.type === 'atrule' && candidate.params === '(max-width: 720px)'
  )
  if (!node) throw new Error('Mobile canvas rules are missing')
  return node
})()

describe('compact mobile landscape layout', () => {
  it('keeps a usable canvas on a short phone viewport', () => {
    const inset = declaration('.angel-canvas-stage', 'inset')
    const values = inset?.type === 'decl' ? inset.value.match(/\d+(?=px)/gu) : null

    expect(inset?.type).toBe('decl')
    expect(inset?.important).toBe(true)
    expect(values).not.toBeNull()
    if (!values || values.length < 3) throw new Error('Canvas inset must define top, horizontal, and bottom space')
    expect(390 - Number(values[0]) - Number(values[2])).toBeGreaterThanOrEqual(170)
  })

  it('allows the sign-in card to scroll on a short screen', () => {
    expect(declaration('.angel-auth', 'overflow-y')?.value).toBe('auto')
  })

  it('shrinks the intro art to fit the available height', () => {
    expect(declaration('.angel-intro-art', 'height')?.value).toContain('160px')
    expect(declaration('.angel-intro-art', 'min-height')?.value).toBe('130px')
  })

  it('keeps the loading panel aligned with the canvas on desktop and mobile', () => {
    expect(declarationIn(stylesheet, '.angel-canvas-loading', 'inset')?.value)
      .toBe(declarationIn(stylesheet, '.angel-canvas-stage', 'inset')?.value)
    expect(declarationIn(mobileLayout, '.angel-canvas-loading', 'inset')?.value)
      .toBe(declarationIn(mobileLayout, '.angel-canvas-stage', 'inset')?.value)
    expect(declaration('.angel-canvas-loading', 'inset')?.value)
      .toBe(declaration('.angel-canvas-stage', 'inset')?.value)
  })
})

describe('intro progress animation', () => {
  it('scales the progress bar from its inherited reveal progress', () => {
    expect(declarationIn(stylesheet, '.intro-progress span', 'transform')?.value)
      .toBe('scaleX(var(--load-progress))')
  })
})

describe('drawing surface background', () => {
  it('keeps the empty sheet white behind the transparent Fabric canvas', () => {
    expect(declarationIn(stylesheet, '.angel-canvas-stage', 'background')?.value).toBe('#fff')
  })
})
