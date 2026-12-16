import { useLayoutEffect, useRef } from 'react'

/**
 * A spring described by Apple's two parameters: damping ratio (1 = no overshoot) and
 * response (roughly how many seconds it takes to arrive). Retargeting keeps the current
 * value and velocity, so an animation can be redirected mid-flight without a jump.
 */
export class Spring {
  value: number
  private target: number
  private velocity = 0
  private readonly stiffness: number
  private readonly friction: number
  private frame = 0
  private last = 0
  private readonly onUpdate: (value: number) => void

  constructor(value: number, onUpdate: (value: number) => void, { damping = 1, response = 0.32 } = {}) {
    this.value = value
    this.target = value
    this.onUpdate = onUpdate
    this.stiffness = (2 * Math.PI / response) ** 2
    this.friction = 4 * Math.PI * damping / response
  }

  set(value: number) {
    this.stop()
    this.value = this.target = value
    this.velocity = 0
    this.onUpdate(value)
  }

  to(target: number) {
    this.target = target
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return this.set(target)
    if (this.frame) return
    this.last = performance.now()
    this.frame = requestAnimationFrame(this.step)
  }

  stop() {
    cancelAnimationFrame(this.frame)
    this.frame = 0
  }

  private step = (now: number) => {
    let remaining = Math.min(0.064, (now - this.last) / 1000)
    this.last = now
    while (remaining > 0) {
      const dt = Math.min(remaining, 1 / 240)
      const force = -this.stiffness * (this.value - this.target) - this.friction * this.velocity
      this.velocity += force * dt
      this.value += this.velocity * dt
      remaining -= dt
    }
    if (Math.abs(this.velocity) < 0.01 && Math.abs(this.value - this.target) < 0.01) {
      this.frame = 0
      this.value = this.target
      this.velocity = 0
      this.onUpdate(this.value)
      return
    }
    this.onUpdate(this.value)
    this.frame = requestAnimationFrame(this.step)
  }
}

/**
 * The selected-segment highlight. Place it as the first child of a segmented control whose
 * buttons use aria-pressed; it follows the pressed button with a critically damped spring.
 */
export function SegmentThumb() {
  const thumb = useRef<HTMLSpanElement>(null)

  useLayoutEffect(() => {
    const element = thumb.current
    const group = element?.parentElement
    if (!element || !group) return
    let x = 0
    let width = 0
    const paint = () => {
      element.style.transform = `translateX(${x}px)`
      element.style.width = `${width}px`
    }
    const left = new Spring(0, (value) => { x = value; paint() })
    const size = new Spring(0, (value) => { width = value; paint() })
    let placed = false
    const place = (animate: boolean) => {
      const pressed = group.querySelector<HTMLElement>(':scope > button[aria-pressed="true"]')
      element.style.opacity = pressed ? '1' : '0'
      if (!pressed) return
      // Controls that wrap onto a second line move the thumb vertically without animation.
      element.style.top = `${pressed.offsetTop}px`
      element.style.height = `${pressed.offsetHeight}px`
      if (animate && placed) {
        left.to(pressed.offsetLeft)
        size.to(pressed.offsetWidth)
      } else {
        left.set(pressed.offsetLeft)
        size.set(pressed.offsetWidth)
      }
      placed = true
    }
    const pressedChanges = new MutationObserver(() => place(true))
    pressedChanges.observe(group, { subtree: true, attributes: true, attributeFilter: ['aria-pressed'] })
    // A resize (the pressed label turning bold, a window resize) re-aims the spring; it never snaps mid-flight.
    const resizes = new ResizeObserver(() => place(true))
    resizes.observe(group)
    place(false)
    return () => {
      pressedChanges.disconnect()
      resizes.disconnect()
      left.stop()
      size.stop()
    }
  }, [])

  return <span ref={thumb} className="segment-thumb" aria-hidden="true" />
}
