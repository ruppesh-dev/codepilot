// Tiny store counting in-flight API requests so one overlay can show "something is loading".
import { useSyncExternalStore } from 'react'

let pending = 0
const listeners = new Set()
const emit = () => listeners.forEach((l) => l())

export const loadingStore = {
  start() {
    pending += 1
    emit()
  },
  end() {
    pending = Math.max(0, pending - 1)
    emit()
  },
}

const subscribe = (l) => {
  listeners.add(l)
  return () => listeners.delete(l)
}

export function useIsLoading() {
  return useSyncExternalStore(subscribe, () => pending > 0)
}
