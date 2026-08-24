# Engineering lifecycle

The platform has one local entry point for inventory, quality, security, build,
infrastructure, runtime-load, and recovery gates:

```powershell
npm run lifecycle:inventory
npm run lifecycle:quick
npm run lifecycle:full
```

Reports are written below `runtime/lifecycle/` by default. Use
`--report-dir <path>` when a durable report is required. The runner never
publishes an image, pushes a branch, or deploys production. Those actions need a
selected environment, credentials, and change approval, and therefore remain
explicit external gates.

## Profiles

- `inventory` validates that every requested action and artifact class is
  accounted for and has existing evidence or an explicit not-applicable reason.
- `quick` adds Python and TypeScript analysis, unit tests, dependency and secret
  scans, the self-contained frontend build, Compose/Kubernetes rendering, and repository
  whitespace checks.
- `full-local` adds local infrastructure, migrations, integration tests, all
  three container builds and fixable high/critical CVE gates, an authenticated load
  benchmark, backup, checksum validation, and an isolated restore drill.

Use `--dry-run` to see every selected gate without executing it and
`--fail-fast` when a short feedback loop is more important than the complete
failure report.
