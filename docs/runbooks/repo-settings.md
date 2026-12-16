# Runbook: GitHub repository settings

Owner: Bedrock (Lourdu Raju) with leads. These settings live in GitHub, not in git, so this file is
their record. Re-apply after any repository move.

## 1. Teams (needs an org owner; token scope `admin:org`)

One team per layer, matching `.github/CODEOWNERS`. Each needs **write** access to the repository,
or CODEOWNERS cannot request it.

```bash
gh auth refresh -s admin:org
for t in leads converse-chat converse-admin weave lens vault cortex-forge conduit keystone \
         shield-proof pulse bedrock relay; do
  gh api -X POST orgs/SujanixPvtLtd/teams -f name="$t" -f privacy=closed
  gh api -X PUT "orgs/SujanixPvtLtd/teams/$t/repos/SujanixPvtLtd/utinix-v1" -f permission=push
done
# then add members: gh api -X PUT orgs/SujanixPvtLtd/teams/<team>/memberships/<github-user>
```

## 2. Labels

```bash
python3 -c 'import yaml,sys; [print(l["name"], l["color"], l["description"], sep="\t") for l in yaml.safe_load(open(".github/labels.yml"))]' |
  while IFS=$'\t' read -r n c d; do gh label create "$n" --color "$c" --description "$d" --force; done
```

## 3. Ruleset on `main`

Pull request required (1 approval, code-owner review, stale approvals dismissed, conversations
resolved), required checks `ci-ok`, `conventional-title`, `pr-size`, squash-only, linear history,
no force push, no deletion. Admins may bypass only through a pull request.

This phase (P0, local), once the lead approves the phase plan, layer owners may use that admin
bypass to squash-merge their own PRs. The ruleset itself is unchanged.

## 4. CI runners

**This phase (P0, local):** no self-hosted runner exists. The `backend` and `web` jobs in
`ci.yml` run on GitHub-hosted arm64 runners (`runs-on: ubuntu-24.04-arm`), which match the
Sparks' aarch64. Nothing to register. The self-hosted runner below returns when Spark B is in
use; until then, skip the rest of this section.

### Self-hosted runner on Spark B (when Spark B is in use; never Spark A)

The repository is public, so a self-hosted runner is reachable by anyone who opens a PR. Three
layers of protection, all required:

1. `ci.yml` runs self-hosted jobs only for pushes and for PRs from branches in this repository.
2. Settings → Actions → General → "Require approval for all outside collaborators".
3. The runner runs as an unprivileged user in a dedicated runner group limited to this repository,
   with no access to production credentials, and is never on Spark A.

Register on Spark B (as the runner user):

```bash
TOKEN=$(gh api -X POST repos/SujanixPvtLtd/utinix-v1/actions/runners/registration-token --jq .token)
./config.sh --url https://github.com/SujanixPvtLtd/utinix-v1 --token "$TOKEN" \
  --labels spark-b --name spark-b-01 --unattended
sudo ./svc.sh install && sudo ./svc.sh start
```

The runner needs: Docker (Testcontainers), uv, Node 22 with corepack. Switch the `backend` and
`web` jobs' `runs-on` to `[self-hosted, linux, ARM64, spark-b]` only after the runner is
registered and online; otherwise those jobs queue and `ci-ok` cannot pass, so PRs cannot merge.

## 5. Security features

Secret scanning with push protection, Dependabot alerts, private vulnerability reporting: on.
Install the Renovate GitHub App for this repository (config in `renovate.json`).
