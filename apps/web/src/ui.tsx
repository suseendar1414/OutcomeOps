import { useEffect, useState, type ButtonHTMLAttributes, type ReactNode } from 'react'
import { clockOffset } from './api'

const TONES = {
  good: 'bg-good-soft text-good',
  bad: 'bg-bad-soft text-bad',
  warn: 'bg-warn-soft text-warn',
  neutral: 'bg-panel text-muted',
}

export const Pill = ({ tone, children }: { tone: keyof typeof TONES; children: ReactNode }) => (
  <span className={`inline-block rounded-full px-2 py-px text-xs font-bold whitespace-nowrap ${TONES[tone]}`}>
    {children}
  </span>
)

export const Card = ({ title, children }: { title: string; children: ReactNode }) => (
  <section className="min-w-0 rounded-xl border border-line p-4">
    <h2>{title}</h2>
    {children}
  </section>
)

export const Empty = ({ children }: { children: ReactNode }) => (
  <div className="rounded-xl border border-dashed border-line p-5 text-center text-muted">{children}</div>
)

export const ErrorNote = ({ error }: { error: Error | null }) =>
  error && (
    <p role="alert" className="mt-2 rounded-lg whitespace-pre-line bg-bad-soft px-3 py-2 text-sm font-semibold text-bad">
      {error.message}
    </p>
  )

const BUTTONS = {
  plain: 'border-line bg-white hover:border-ink',
  primary: 'border-ink bg-ink text-white',
  danger: 'border-bad bg-bad text-white',
}

export const Button = ({
  look = 'plain',
  ...props
}: { look?: keyof typeof BUTTONS } & ButtonHTMLAttributes<HTMLButtonElement>) => (
  <button
    className={`min-h-10 rounded-lg border px-3.5 py-1.5 font-bold disabled:cursor-not-allowed disabled:opacity-40 ${BUTTONS[look]}`}
    {...props}
  />
)

/** Server time in ms, re-rendering every second. */
export function useNow() {
  const [, tick] = useState(0)
  useEffect(() => {
    const timer = setInterval(() => tick((n) => n + 1), 1000)
    return () => clearInterval(timer)
  }, [])
  return Date.now() + clockOffset
}

/** Minutes between two times, sped up by the demo clock. */
export const minutesBetween = (from: string | number, to: string | number, demoClock: number) =>
  ((new Date(to).getTime() - new Date(from).getTime()) / 60000) * demoClock

export function formatMinutes(minutes: number) {
  const m = Math.abs(Math.round(minutes))
  const text = m >= 60 ? `${Math.floor(m / 60)}h ${String(m % 60).padStart(2, '0')}m` : `${m}m`
  return Math.round(minutes) < 0 ? `−${text}` : text
}
