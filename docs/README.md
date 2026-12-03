# spire-sm-download docs

| Page | What it answers |
|---|---|
| [architecture/overview.md](architecture/overview.md) | What the job does, how it is orchestrated, the Spire data facts |
| [operations/running.md](operations/running.md) | Run it, read the exit codes, verify output, recover, set up a new machine, cut over from the old job |
| [decisions/2026-12-01-netcdf-only-resume.md](decisions/2026-12-01-netcdf-only-resume.md) | Why NetCDF only, why resume-from-disk, why a one-shot container |

The Dagster side (asset, job, schedule, env vars) is documented in the orchestrator repo:
`docs/pipelines/spire_sm.md` and `docs/operations/runbooks/spire_sm.md`.
