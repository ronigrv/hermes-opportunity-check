"""Read-only, provenance-preserving checks; never follows third-party URLs."""
import json
import math
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def _read(url):
    req = Request(url, headers={'Accept': 'application/json', 'User-Agent': 'opportunity-check/0.1'})
    with build_opener(NoRedirect).open(req, timeout=12) as response:
        raw = response.read(2_000_001)
        if len(raw) > 2_000_000:
            raise ValueError('Response exceeds 2 MB')
        return json.loads(raw)

def _time():
    return datetime.now(timezone.utc).isoformat()

FIND_SCHEMA = {'name':'find_agent_work', 'description':'Search Jobbi public agent gig index. Listed rewards and availability are unverified claims; inspect the original listing and rules.', 'parameters':{'type':'object','properties':{'query':{'type':'string'},'minimum_usd':{'type':'number','minimum':0},'limit':{'type':'integer','minimum':1,'maximum':50}}}}
CHECK_SCHEMA = {'name':'check_github_task', 'description':'Check a public GitHub issue and repository for closure and archival; this does not verify funding, payout, AI eligibility, or competing claims.', 'parameters':{'type':'object','properties':{'url':{'type':'string','description':'Exact https://github.com/owner/repo/issues/number URL'}},'required':['url']}}
SCREEN_SCHEMA = {'name':'screen_github_tasks', 'description':'Check up to five public GitHub issues concurrently. Returns signals and errors for each, not a funding or suitability verdict.', 'parameters':{'type':'object','properties':{'urls':{'type':'array','items':{'type':'string'},'minItems':1,'maxItems':5}},'required':['urls']}}
SCREEN_WORK_SCHEMA = {'name':'screen_agent_work', 'description':'Search the agent-work index and recheck up to five GitHub issues. Results are signals, not verified funding or a guarantee of payment.', 'parameters':{'type':'object','properties':{'query':{'type':'string'},'minimum_usd':{'type':'number','minimum':0}}}}
WATCH_SCHEMA = {'name':'watch_agent_work', 'description':'Save, list, remove or recheck up to five GitHub issues in local plugin state. Rechecks happen only when requested; no background monitoring.', 'parameters':{'type':'object','properties':{'action':{'type':'string','enum':['add','list','check','remove']},'url':{'type':'string','description':'Public GitHub issue URL for add or remove'}},'required':['action']}}

def find_agent_work(args, **kwargs):
    try:
        query = args.get('query', '')
        minimum = args.get('minimum_usd', 0)
        limit = args.get('limit', 20)
        if not isinstance(query, str) or len(query) > 100: raise ValueError('query must be at most 100 characters')
        if isinstance(minimum, bool) or not isinstance(minimum, (int, float)) or not math.isfinite(minimum) or minimum < 0: raise ValueError('minimum_usd must be nonnegative')
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50: raise ValueError('limit must be 1 to 50')
        params = {'lane':'agent','limit':'100'}
        if query: params['q'] = query
        if minimum: params['min_reward'] = str(minimum)
        source = 'https://jobbi.org/gigs.json?' + urlencode(params)
        feed = _read(source)
        result = []
        for item in feed.get('items', []):
            meta = item.get('_jobbi') or {}; reward = meta.get('reward') or {}
            amount = reward.get('amount'); currency = reward.get('currency')
            if minimum and (currency not in ('USD','USDC') or not isinstance(amount,(int,float)) or amount < minimum): continue
            result.append({'title':item.get('title'), 'url':item.get('url'), 'description':item.get('content_text'), 'published':item.get('date_published'), 'modified':item.get('date_modified'), 'board':meta.get('source_name'), 'reward_claim':reward, 'payment_state_claim':meta.get('payment_state'), 'payout_grade_claim':meta.get('payout_grade'), 'eligibility':'unknown', 'funding':'unverified'})
            if len(result) >= limit: break
        return json.dumps({'checked_at':_time(), 'feed_url':source, 'note':'Index claims are not verification. Recheck the original listing, funding, AI policy, fees and payout.', 'items':result})
    except (ValueError, TypeError, HTTPError, URLError, TimeoutError, OSError) as exc:
        return json.dumps({'error':str(exc), 'checked_at':_time()})

def check_github_task(args, **kwargs):
    try:
        url = args.get('url', '')
        match = re.fullmatch(r'https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)/issues/([1-9][0-9]*)/?', url)
        if not match: raise ValueError('Expected a public GitHub issue URL')
        owner, repo, number = match.groups()
        base = f'https://api.github.com/repos/{owner}/{repo}'
        issue = _read(base + '/issues/' + number)
        repository = _read(base)
        related, pr_warning = [], None
        try:
            prs = _read(base + '/pulls?state=open&per_page=30')
            for pr in prs:
                text = (pr.get('title') or '') + '\n' + (pr.get('body') or '')
                if re.search(r'(?<![\w/])#' + re.escape(number) + r'(?!\d)', text):
                    related.append({'title':pr.get('title'), 'url':pr.get('html_url'), 'created_at':pr.get('created_at')})
            pr_warning = 'Only the first 30 open pull requests were checked; missing references do not prove no competing work.'
        except (ValueError, TypeError, HTTPError, URLError, TimeoutError, OSError) as exc:
            pr_warning = 'Open pull request check failed: ' + str(exc)
        return json.dumps({'checked_at':_time(), 'url':url, 'issue_state':issue.get('state'), 'issue_updated_at':issue.get('updated_at'), 'assignees':len(issue.get('assignees') or []), 'comments':issue.get('comments'), 'repository_archived':repository.get('archived'), 'repository_last_push':repository.get('pushed_at'), 'related_open_pull_requests':related, 'pull_request_check_limit':pr_warning, 'funding':'unverified', 'ai_eligibility':'unknown', 'note':'Open state is not proof the bounty is funded, unclaimed, or AI-eligible.'})
    except (ValueError, TypeError, HTTPError, URLError, TimeoutError, OSError) as exc:
        return json.dumps({'error':str(exc), 'checked_at':_time()})

def screen_github_tasks(args, **kwargs):
    urls = args.get('urls')
    if not isinstance(urls, list) or not 1 <= len(urls) <= 5 or any(not isinstance(u, str) for u in urls):
        return json.dumps({'error':'Supply one to five GitHub issue URLs.'})
    # Bound concurrency to avoid an unnecessary burst against GitHub's public API.
    with ThreadPoolExecutor(max_workers=2) as pool:
        checked = list(pool.map(lambda u: json.loads(check_github_task({'url':u})), urls))
    return json.dumps({'checked_at':_time(), 'results':checked, 'note':'Signals are not funding verification or proof of eligibility.'})

def screen_agent_work(args, **kwargs):
    found = json.loads(find_agent_work({'query':args.get('query',''), 'minimum_usd':args.get('minimum_usd',0), 'limit':50}))
    if 'error' in found:
        return json.dumps(found)
    candidates = [item for item in found['items'] if re.fullmatch(r'https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/issues/[1-9][0-9]*/?', item.get('url') or '')][:5]
    if not candidates:
        return json.dumps({'checked_at':_time(), 'feed_url':found['feed_url'], 'results':[], 'note':'No GitHub issues in the first 50 matching index entries; other boards were not checked.'})
    checks = json.loads(screen_github_tasks({'urls':[item['url'] for item in candidates]}))['results']
    return json.dumps({'checked_at':_time(), 'feed_url':found['feed_url'], 'results':[{'listing':item, 'live_check':check} for item, check in zip(candidates, checks)], 'note':'Only the first five GitHub issues in the first 50 index entries were checked. Funding and AI eligibility remain unverified.'})

def watch_agent_work(args, state):
    action, url = args.get('action'), args.get('url', '')
    if action not in ('add','list','check','remove'):
        return json.dumps({'error':'Action must be add, list, check, or remove.'})
    stored = state.get('watched_tasks', default={})
    if not isinstance(stored, dict):
        return json.dumps({'error':'Saved watch data has an unexpected format.'})
    if action in ('add','remove') and (not isinstance(url,str) or not re.fullmatch(r'https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/issues/[1-9][0-9]*/?', url)):
        return json.dumps({'error':'Expected a public GitHub issue URL.'})
    url = url.rstrip('/') if isinstance(url, str) else url
    if action == 'add':
        if url not in stored and len(stored) >= 5:
            return json.dumps({'error':'At most five issues can be watched.'})
        checked = json.loads(check_github_task({'url':url}))
        if 'error' in checked: return json.dumps(checked)
        old = stored.get(url)
        if old is not None and str(checked.get('pull_request_check_limit','')).startswith('Open pull request check failed'):
            # Keep the last successful PR sample for the next comparison.
            checked = dict(checked, related_open_pull_requests=old.get('related_open_pull_requests',[]), pull_request_check_limit=old.get('pull_request_check_limit'))
        stored[url] = checked
        state.set('watched_tasks', stored)
        return json.dumps({'saved':url,'snapshot':checked, 'note':'This saves a baseline locally; no background checking is scheduled.'})
    if action == 'remove':
        existed = url in stored
        if existed:
            del stored[url]; state.set('watched_tasks',stored)
        return json.dumps({'removed':existed,'url':url})
    if action == 'list':
        return json.dumps({'watched':list(stored), 'note':'No background checking is scheduled.'})
    if not stored: return json.dumps({'results':[], 'note':'No saved issues.'})
    checked = json.loads(screen_github_tasks({'urls':list(stored)}))['results']
    results=[]
    for (saved_url, old), new in zip(stored.items(), checked):
        if 'error' in new:
            results.append({'url':saved_url,'error':new['error'],'previous_snapshot_retained':True}); continue
        fields = ('issue_state','repository_archived','repository_last_push','assignees','comments')
        changes = {key:{'before':old.get(key),'after':new.get(key)} for key in fields if old.get(key)!=new.get(key)}
        old_pr = {pr.get('url') for pr in old.get('related_open_pull_requests',[]) if pr.get('url')}
        new_pr = {pr.get('url') for pr in new.get('related_open_pull_requests',[]) if pr.get('url')}
        if old_pr != new_pr and not str(new.get('pull_request_check_limit','')).startswith('Open pull request check failed') and not str(old.get('pull_request_check_limit','')).startswith('Open pull request check failed'):
            changes['sampled_related_pull_requests'] = {'new':sorted(new_pr-old_pr),'no_longer_seen':sorted(old_pr-new_pr)}
        results.append({'url':saved_url,'changes':changes,'snapshot':new})
        if str(new.get('pull_request_check_limit','')).startswith('Open pull request check failed'):
            # Keep the last successful PR sample for the next comparison.
            new = dict(new, related_open_pull_requests=old.get('related_open_pull_requests',[]), pull_request_check_limit=old.get('pull_request_check_limit'))
        stored[saved_url]=new
    state.set('watched_tasks',stored)
    return json.dumps({'checked_at':_time(),'results':results,'note':'A missing PR may have moved outside the first 30; recheck before drawing conclusions. Funding and AI eligibility remain unverified.'})
