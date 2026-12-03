import { useMutation, useQueryClient } from '@tanstack/react-query'
import { post, type Incident } from './api'

/** Report a failure, then go to the incident it opened (or the one already active). */
export function useSimulate() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (failureId: string) =>
      post<Incident>('/events', { type: 'failure', failure_mode_id: failureId }),
    onSuccess: (incident) => {
      client.setQueryData(['incident', incident.id], incident)
      client.invalidateQueries({ queryKey: ['incidents'] })
      client.invalidateQueries({ queryKey: ['decisions'] })
      location.hash = `incident/${incident.id}`
    },
  })
}
