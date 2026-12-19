import importlib.util
import json
import unittest
from pathlib import Path
from unittest.mock import patch
from email.message import Message
from urllib.error import HTTPError

spec = importlib.util.spec_from_file_location('opportunity_tools', Path(__file__).with_name('tools.py'))
tools = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tools)

class OpportunityChecks(unittest.TestCase):
    def test_only_exact_public_github_issue_urls_are_accepted(self):
        for url in ('http://github.com/a/b/issues/1', 'https://github.com.evil/a/b/issues/1', 'https://github.com/a/b/issues/1?token=x', 'https://user@github.com/a/b/issues/1'):
            with patch.object(tools, '_read') as read:
                self.assertIn('error', json.loads(tools.check_github_task({'url':url})))
                read.assert_not_called()

    def test_flags_related_pr_without_claiming_funding(self):
        issue = {'state':'open', 'assignees':[], 'comments':2}
        repo = {'archived':False, 'pushed_at':'2025-01-01T00:00:00Z'}
        prs = [{'title':'Fix #4', 'html_url':'https://github.com/a/b/pull/9'}, {'title':'Fix #40'}]
        with patch.object(tools, '_read', side_effect=[issue, repo, prs]):
            result=json.loads(tools.check_github_task({'url':'https://github.com/a/b/issues/4'}))
        self.assertEqual(len(result['related_open_pull_requests']), 1)
        self.assertEqual(result['funding'], 'unverified')
        self.assertEqual(result['ai_eligibility'], 'unknown')
        self.assertIn('first 30', result['pull_request_check_limit'])

    def test_minimum_filters_unknown_and_non_usd_rewards(self):
        def item(currency, amount):
            return {'title':currency, '_jobbi':{'reward':{'currency':currency,'amount':amount}}}
        feed={'items':[item('USD',10),item('USDC',None),item('BTC',100)]}
        with patch.object(tools, '_read', return_value=feed):
            result=json.loads(tools.find_agent_work({'minimum_usd':5}))
        self.assertEqual([i['title'] for i in result['items']], ['USD'])
        self.assertEqual(result['items'][0]['funding'], 'unverified')

    def test_partial_pr_failure_is_disclosed(self):
        with patch.object(tools, '_read', side_effect=[{'state':'open'},{'archived':False}, OSError('unavailable')]):
            result=json.loads(tools.check_github_task({'url':'https://github.com/a/b/issues/4'}))
        self.assertIn('failed', result['pull_request_check_limit'])
        self.assertEqual(result['issue_state'], 'open')

    def test_batch_keeps_individual_failures(self):
        with patch.object(tools, 'check_github_task', side_effect=lambda args: json.dumps({'url':args['url']})):
            result=json.loads(tools.screen_github_tasks({'urls':['one','two']}))
        self.assertEqual([x['url'] for x in result['results']], ['one','two'])
        self.assertIn('error',json.loads(tools.screen_github_tasks({'urls':['x']*6})))

    def test_combined_screen_preserves_listing_and_check(self):
        feed={'feed_url':'https://jobbi.org/gigs.json', 'items':[{'url':'https://github.com/a/b/issues/4','title':'A'}, {'url':'https://elsewhere.invalid/1'}]}
        checked={'results':[{'issue_state':'closed','funding':'unverified'}]}
        with patch.object(tools, 'find_agent_work', return_value=json.dumps(feed)), patch.object(tools, 'screen_github_tasks', return_value=json.dumps(checked)):
            result=json.loads(tools.screen_agent_work({}))
        self.assertEqual(result['results'][0]['listing']['title'], 'A')
        self.assertEqual(result['results'][0]['live_check']['issue_state'], 'closed')
        self.assertEqual(len(result['results']), 1)

    def test_watch_reports_changes_and_retains_baseline_on_failure(self):
        class Memory:
            def __init__(self): self.data={}
            def get(self,k,default=None): return self.data.get(k, default)
            def set(self,k,v): self.data[k]=v
        state=Memory(); url='https://github.com/a/b/issues/4'
        first={'issue_state':'open','repository_archived':False,'related_open_pull_requests':[{'url':'https://github.com/a/b/pull/1'}], 'pull_request_check_limit':'first 30'}
        with patch.object(tools,'check_github_task',return_value=json.dumps(first)):
            self.assertEqual(json.loads(tools.watch_agent_work({'action':'add','url':url},state))['saved'],url)
        with patch.object(tools,'screen_github_tasks',return_value=json.dumps({'results':[{'error':'temporary'}]})):
            result=json.loads(tools.watch_agent_work({'action':'check'},state))
        self.assertTrue(result['results'][0]['previous_snapshot_retained'])
        self.assertEqual(state.data['watched_tasks'][url]['issue_state'],'open')
        changed=dict(first,issue_state='closed')
        with patch.object(tools,'screen_github_tasks',return_value=json.dumps({'results':[changed]})):
            result=json.loads(tools.watch_agent_work({'action':'check'},state))
        self.assertEqual(result['results'][0]['changes']['issue_state'],{'before':'open','after':'closed'})
        self.assertTrue(json.loads(tools.watch_agent_work({'action':'remove','url':url},state))['removed'])

    def test_watch_add_preserves_baseline(self):
        class Memory:
            def __init__(self): self.data={}
            def get(self,k,default=None): return self.data.get(k, default)
            def set(self,k,v): self.data[k]=v
        state=Memory(); url='https://github.com/a/b/issues/4'
        issue={'state':'open','updated_at':'2025-01-01T00:00:00Z','assignees':[],'comments':1}
        repo={'archived':False,'pushed_at':'2025-01-01T00:00:00Z'}
        prs=[{'title':'Fix #4','html_url':'https://github.com/a/b/pull/9'}]
        with patch.object(tools,'_read',side_effect=[issue,repo,prs]):
            self.assertEqual(json.loads(tools.watch_agent_work({'action':'add','url':url},state))['saved'],url)
        baseline=state.data['watched_tasks'][url]
        baseline_prs=baseline['related_open_pull_requests']
        baseline_limit=baseline['pull_request_check_limit']
        # Re-add (refresh): the issue is fresh but /pulls is transiently forbidden.
        # The good PR sample and the last good check limit must survive.
        refreshed=dict(issue, comments=2)
        headers=Message(); headers['Content-Type']='application/json'
        failure=HTTPError('https://api.github.com/repos/a/b/pulls',403,'Forbidden',headers,None)
        with patch.object(tools,'_read',side_effect=[refreshed,repo,failure]):
            result=json.loads(tools.watch_agent_work({'action':'add','url':url},state))
        self.assertEqual(result['saved'],url)
        stored=state.data['watched_tasks'][url]
        self.assertEqual(stored['comments'],2)
        self.assertEqual(stored['related_open_pull_requests'],baseline_prs)
        self.assertEqual(stored['pull_request_check_limit'],baseline_limit)

if __name__ == '__main__': unittest.main()
