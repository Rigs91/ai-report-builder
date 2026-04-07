# Publish Steps

## Recommended repo identity

- Repo name: `ai-report-builder`
- GitHub About text: `Guided AI report builder for turning messy spreadsheets into trustworthy, export-ready reports.`
- Suggested GitHub topics:
  - `ai`
  - `analytics`
  - `reporting`
  - `fastapi`
  - `nextjs`
  - `data-quality`
  - `ollama`
  - `openai`
  - `semantic-modeling`
  - `product-management`

## Branching and commit flow

1. Confirm the worktree is clean:

```powershell
git status --short
```

2. Create the public release branch if needed:

```powershell
git checkout -b main
```

3. Commit the release cut:

```powershell
git add .
git commit -m "Prepare public portfolio release"
```

## GitHub CLI flow

1. Check authentication:

```powershell
gh auth status
```

2. Create and push the repo:

```powershell
gh repo create ai-report-builder --public --source=. --remote=origin --push --description "Guided AI report builder for turning messy spreadsheets into trustworthy, export-ready reports."
```

3. Set topics:

```powershell
gh api --method PUT repos/:owner/ai-report-builder/topics -f names[]="ai" -f names[]="analytics" -f names[]="reporting" -f names[]="fastapi" -f names[]="nextjs" -f names[]="data-quality" -f names[]="ollama" -f names[]="openai" -f names[]="semantic-modeling" -f names[]="product-management"
```

## Suggested homepage

If you do not have a hosted deployment yet, leave the GitHub homepage blank and use the README plus screenshots as the public landing experience.

If you later host a live version, point the homepage to the deployed demo and keep the README screenshots aligned with the current flow.
