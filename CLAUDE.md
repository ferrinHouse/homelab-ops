# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this repository is

`homelab-ops` is the infrastructure-as-config repo for the Ferrin Homelab: Kubernetes manifests and Helm
values for a hybrid k3s cluster (Raspberry Pi ARM64 + x86_64), backed by an OpenMediaVault NFS server.
Apart from the IT agent (`agent/it-agent/`, stdlib Python with unit tests in `tests/`; see `docs/it-agent.md`),
there is no application source code, build step, or linter here — the repository *is* the deployment
configuration, and "correctness" means valid YAML/Helm values that a self-hosted GitHub Actions runner
applies directly to the live cluster.

Read [README.md](README.md) first — it has the full architecture diagram, node inventory, storage matrix,
port allocations, and an "operations runbook" for common debugging questions. Do not duplicate that detail
here; this file only adds what a Claude session needs to act safely and correctly.

## Two deployment models — know which one a file belongs to

- **Model A — GitOps via CI**: a push to `main` touching `k8s/monitoring/**`, `k8s/storage/**`,
  `k8s/configs/**`, `agent/**`, or the workflow itself runs [`.github/workflows/ci.yaml`](.github/workflows/ci.yaml)
  against the live cluster; its `paths:` list is the authority. `k8s/configs/` manifests are applied from an
  explicit list in `ci.yaml`, so a new manifest there also needs a line in `ci.yaml`. There is no staging
  environment and no dry-run gate — merging to `main` deploys.
- **Model B — direct host manifests**: Some application workloads (npm, mealie, plex, familyTravel,
  cloudflare-ddns, obsidian) are also mirrored as loose YAML files under `/home/mferrin/` directly on the
  `kubeprime` node and applied manually with `sudo k3s kubectl apply -f`. The copies under `k8s/configs/`
  in this repo are the source of truth that CI pushes out; keep them in sync with what's actually running
  if you learn the two have diverged.

Because pushing to `main` triggers a real deployment to physical hardware, treat changes under `k8s/**` as
high-blast-radius: confirm with the user before pushing changes to `main` for files that will actually
redeploy a running service, and check a change against the `paths:` trigger list in `ci.yaml` before
assuming it will (or won't) trigger CI.

## Host-level files (`hosts/**`) are NOT deployed by CI

`hosts/<node>/` holds files that live on a node's own filesystem, outside Kubernetes (currently
`hosts/yoga-node/90-flannel-heal`, a NetworkManager dispatcher script, `hosts/yoga-node/kiosk-restart.*`, a nightly
restart of the HA touchscreen kiosk, `hosts/yoga-node/k3s-memory-reserve.yaml`, a k3s drop-in reserving memory for
Frigate and the kiosk, `hosts/yoga-node/frigate/` (Frigate's compose file, config and setup script),
`hosts/homeassistant/` (HA packages and the kiosk dashboard; see its README),
`hosts/yoga-node/rsyslog-wyze.conf` + `logrotate-wyze`, the receiver for the Wyze cams' remote logs,
`hosts/wyzecams/` (the Thingino cams' remote-logging setup, kernel-log forwarder and known issues; see its README),
and `hosts/pinas/` + `hosts/kubeprime/`, the NAS
self-heal watchdog, pod-bounce timer and fan installer; see `hosts/pinas/README.md`). `ci.yaml` neither watches nor
applies this directory, and its runner is on `kubeprime`, so merging a change here installs nothing. The repo
copy is the source of truth and a record; a human has to install it on the node (each file's header and the
README runbook give the command). If you change one, say so plainly rather than implying it is live. The files
are pinned to LF line endings in `.gitattributes` because a CRLF shebang breaks them on Linux.

## Monitoring strategy (Grafana + Checkmk)

[`docs/monitoring-strategy.md`](docs/monitoring-strategy.md) is the working record for how Grafana and Checkmk
split monitoring duties: current Checkmk setup and the rules created in it, the phased plan, the agreed
decisions (email only, unified overview dashboard, top alerts), gateway/wifi findings, SSH aliases, and
Checkmk REST API gotchas. Read it before touching monitoring or Checkmk, and update its "Open items" as work
lands. The Checkmk site is configured through its UI/API, so its rules are **not** in this repo; that doc is
the only record of them.

## Alloy log pipeline (`k8s/monitoring/config.alloy`)

The `config.alloy` file defines Grafana Alloy's log-processing pipeline and has a non-obvious constraint:
the Alloy Helm chart passes `configMap.content` through Helm's `tpl` function before Alloy ever parses it.
That means **Go-template delimiters (`{{ }}`) anywhere in this file — including inside comments — get
evaluated and swallowed by Helm first**, breaking Alloy's own `stage.template` syntax. Use `stage.replace`
instead of `stage.template` for simple substitutions, and never introduce `{{ }}` in this file.

The pipeline is split into three tiers by `stage.match` selectors, matched in order:
1. **Tier 1** — logfmt monitoring-stack components (`grafana`, `loki`, `prometheus-server`, `alloy`).
   Normalizes Prometheus's uppercase `level=INFO` to lowercase to match the others, since dashboards query
   on lowercase `level`.
2. **Tier 2** — the Whiskey Tracker app (`namespace="default", container="whiskey-web"`), which logs
   structured JSON with .NET's own level vocabulary (Trace/Debug/Information/Warning/Error/Critical), a
   different alphabet from Tier 1's info/warn/error. EF Core's logged SQL (`commandText`) is kept as
   structured metadata rather than a label, since it's unbounded free text.
3. **Tier 3** — everything else (postgres, mealie, npm, plex, couchdb, cloudflare-ddns, travel-site,
   kube-system addons) passes through untouched — there's deliberately no `stage.match` block for it.

Separately from the pod pipeline, `loki.source.syslog "gateway"` takes the router's syslog (UDP hostPort 5514,
`values-alloy.yaml`) as `job="gateway"`, with `level`, `app` (syslog tag) and `host` labels; the router side is
set by hand (see `docs/monitoring-strategy.md` section 5).

In the pod pipeline, only `level` is promoted to a Loki label; message/logger/caller/query-text fields are intentionally kept
out of labels to avoid blowing up stream cardinality.

## Grafana dashboards (`k8s/monitoring/dashboards/*.json`)

Dashboard JSON files are hand-authored/exported Grafana dashboard definitions. Only
`homelab-overview.json` is provisioned (ConfigMap `homelab-dashboards`, built by `ci.yaml`, mounted via
`values-grafana.yaml`); the others were imported by hand and the repo copies are a record. When editing panels, check `config.alloy` for which `level` values and labels are
actually available for the namespace/container you're querying — a panel filtering on a label that Alloy
never emits for that tier will silently return no data rather than erroring.

## Common commands

There's no local build/lint/test cycle. The commands that matter operate on the live cluster or its CI:

```bash
# Validate a values file / manifest is well-formed YAML before pushing
# On kubeprime as shown; from this workstation plain `kubectl` works read-only (see below)
sudo k3s kubectl get nodes -o wide
sudo k3s kubectl get pods -A -o wide
sudo k3s kubectl get pvc -A

# Inspect what CI actually deployed for a Helm release
sudo KUBECONFIG=/etc/rancher/k3s/k3s.yaml helm get values <release> -n monitoring

# Manually trigger the deploy workflow without a push
gh workflow run ci.yaml
```

Because there's no CI dry-run, the closest thing to "testing" a change before it deploys is: check the
YAML is valid, check the Helm chart's values schema (`helm show values <chart>`) for the fields you're
setting, and find the `ci.yaml` step your change falls into (Helm upgrades with their secrets, the
dashboards ConfigMap, the explicit `kubectl apply` list for `k8s/configs/`, or the IT-agent deploy) —
a file no step names is not deployed even when it triggers the workflow.

## Claude's kubectl access is read-only

On the Windows workstation, Claude Code's `KUBECONFIG` points at `~/.kube/claude-ro.yaml` (context
`homelab-ro`, ServiceAccount `kube-system/claude-readonly`, defined in
[`k8s/rbac/claude-readonly.yaml`](k8s/rbac/claude-readonly.yaml)). It can read everything except Secrets
and cannot write or exec. `k8s/rbac/` is not deployed by CI. For a write, either propose the change
through a PR or run the command with `--kubeconfig ~/.kube/config` (the admin config), which prompts
the user for approval.

## Secrets

Never commit credential values. Manifests reference secrets via `secretKeyRef` only; the actual values are
GitHub Actions repository secrets that `ci.yaml` materializes into Kubernetes `Secret` objects on deploy.
`cloudflare-secrets`, `travel-secrets`, and `ghcr-secret` are the exception — they're created out-of-band
directly on the cluster and are *not* managed by `ci.yaml`, so a change to those needs a manual
`kubectl create secret` on `kubeprime`, not just a push to `main`.

## Git workflow

- `main` is protected — do not commit directly to it. Create a `feature/<description>` or
  `fix/<description>` branch, commit there, push, and open a PR (`gh pr create`).
- Merging a PR to `main` immediately deploys anything in `ci.yaml`'s `paths:` list (`k8s/monitoring/**`,
  `k8s/storage/**`, `k8s/configs/**`, `agent/**`) to the live cluster via the self-hosted runner — factor
  that into when you suggest merging, not just when you suggest pushing.
