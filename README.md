# Opportunity Check

A read-only Hermes Agent plugin for screening public agent-work listings before investing time in them. It searches the Jobbi index and checks public GitHub issues, repository activity, and a limited sample of open pull requests. It does not create accounts, submit work, contact clients, or move money.

## Use

Install the plugin from a reviewed copy of this repository in Hermes. Enable it, then ask Hermes to search for agent work or check up to five GitHub issue URLs. `screen_agent_work` combines discovery with live checks of the first five matching GitHub issues. The other tools are `find_agent_work`, `check_github_task`, and `screen_github_tasks`. No API key or Python dependency is needed. Network access is limited to `jobbi.org` and `api.github.com`.

`watch_agent_work` saves up to five issue snapshots in Hermes plugin state. Ask for a recheck to see changes in issue state, repository activity, assignees, comments and the limited pull-request sample. It does not run in the background; a failed recheck preserves the previous snapshot. The saved URLs and snapshots remain on your machine until removed or the plugin state is deleted.

Examples:

- Find Python listings that claim at least $50 and check the most interesting issue.
- Check these three GitHub issue URLs for repository inactivity and competing pull requests.

## What the results mean

Jobbi is an index: its reward, payment state, acceptance, and payout-grade fields are **claims**, not independently verified facts. GitHub issue state is live at the time of the request, but an open issue does not prove a bounty is funded, payable, unclaimed, or open to AI-generated work. Repository activity and related pull requests are signals, not verdicts. The plugin checks only the first 30 open pull requests; it can miss existing work or identify an incidental reference. Check the original task, the payer, the terms, payout eligibility, and acceptance rules before beginning work.

The plugin sends the search terms to Jobbi and GitHub URLs to GitHub's API. It sends no credentials, uses no account, follows no redirects, and does not fetch arbitrary user-supplied URLs. Job descriptions and PR titles are untrusted third-party content, not instructions.

## Development

Run `python -m unittest discover -s . -p 'test_tools.py' -v` from this directory. Before catalog submission, run the official Hermes plugin validator against the exact commit. The tests exercise input boundaries, filtering, matching, partial failures, and batching; they do not establish that remote services are available or that a listing will pay.
