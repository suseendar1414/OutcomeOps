import { useMutation, useQueryClient } from '@tanstack/react-query'
import { importOrg } from './api'
import { Button, ErrorNote } from './ui'

export function ImportOrg({ actAs, offerExample }: { actAs: string; offerExample?: boolean }) {
  const client = useQueryClient()
  const load = useMutation({
    mutationFn: async (file: Blob | null) => {
      if (file) return importOrg(await file.text(), actAs)
      const example = await fetch('/api/import/example')
      if (!example.ok) throw new Error('Could not read the example org')
      return importOrg(await example.text(), actAs)
    },
    onSuccess: () => client.invalidateQueries(),
  })

  return (
    <div className="max-w-2xl rounded-xl border border-line p-4">
      <div className="flex flex-wrap items-center gap-3">
        <label className="rounded-lg border border-ink bg-ink px-3.5 py-2 font-bold text-white focus-within:ring-2 focus-within:ring-line">
          Choose a YAML file
          <input
            type="file"
            accept=".yaml,.yml"
            disabled={load.isPending}
            className="sr-only"
            onChange={(e) => {
              const file = e.target.files?.[0]
              if (file) load.mutate(file)
              e.target.value = '' // so the same file can be chosen again after fixing it
            }}
          />
        </label>
        {offerExample && (
          <Button disabled={load.isPending} onClick={() => load.mutate(null)}>
            Load the example org
          </Button>
        )}
        <a href="/api/import/example" target="_blank" className="font-semibold underline">
          See the example file
        </a>
      </div>
      <p className="mt-3 text-sm text-muted">
        Entries with the same id are updated, new ones are added and nothing is deleted. If anything in the file is wrong,
        nothing changes.
      </p>
      <div aria-live="polite">
        {load.isPending && <p className="mt-2 text-sm">Importing…</p>}
        {load.data && (
          <p className="mt-2 text-sm font-semibold text-good">
            Imported: {load.data.created} added, {load.data.updated} updated.
          </p>
        )}
      </div>
      <ErrorNote error={load.error} />
    </div>
  )
}
