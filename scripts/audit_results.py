"""离线重算主指标并核对实验输入、逐行预测和汇总文件的一致性。"""
import csv
import hashlib
import json
import math
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / 'reports'


def read_rows(p):
    with p.open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def audit():
    sets = set()
    for dataset, suffix in [('test',''), ('challenge','-challenge'), ('holdout','-holdout'),('rooms','-rooms')]:
        path = ROOT / f'data/{dataset}.csv'
        data = read_rows(path)
        truth = {row['id']:row for row in data}
        texts = {row['text'] for row in data}
        assert len(data)==len(truth)==len(texts)
        if dataset != "rooms":
            assert not texts & sets
            sets |= texts
        else:
            assert len({r["room"] for r in data})==6
        summaries = []
        for tag in ['live'+suffix,'laya'+suffix]:
            report = json.loads((REPORTS/f'{tag}.json').read_text('utf8'))
            assert report['dataset_sha256'] == hashlib.sha256(path.read_bytes()).hexdigest()
            assert len(report['initial_state'])==(25 if dataset=="rooms" else 9)
            expected = {'laya','laya_policy'} if tag.startswith('laya') else {'rules','llm'}
            assert set(report['results'])==expected
            summaries.append((report['model'], report['build'], report['prompt_sha256']))
            detail = read_rows(REPORTS/f'{tag}-predictions.csv')
            errors = read_rows(REPORTS/f'{tag}-errors.csv')
            assert len(detail)==len(truth)*len(report['results'])
            for mode, m in report['results'].items():
                current = [r for r in detail if r['mode']==mode]
                assert {r['id'] for r in current}==set(truth) and len(current)==len(truth)
                assert m['count']==len(current) and m['accuracy']==round(100*m['correct']/len(current),2)
                if tag.startswith('laya'):
                    traces = [(r, json.loads(r['trace'])) for r in current]
                    assert sum(len(t) for _, t in traces) == m['clauses']
                    scenes = [(r, t[0]) for r,t in traces if r['group']=='scene' and len(t)==1]
                    assert len(scenes) == m['scene_single']
                    assert sum(t['label']==truth[r['id']]['scene'] for r,t in scenes)==m['scene_top1']
                    assert m['clauses'] > 0
                    assert sum(r['route']=='llm' for r in current)==m['routes'].get('llm',0)
                    assert sum(r['failure']=='service' for r in current)==m['failures'].get('service',0)
                    assert all(0<=step['confidence']<=1 for _,t in traces for step in t)
                    assert all(r['route'] in ('laya','guard','llm','local') for r in current if mode.startswith('laya'))
                failed = set()
                for r in current:
                    gold = truth[r['id']]
                    assert r['text']==gold['text'] and r['group']==gold['group']
                    reject=gold["reject"]=='1'
                    match=(r['failure']=='refused' and r['actions']=='{}' and not r['query']) if reject else (
                        not r['failure'] and r['scene']==gold['scene'] and json.loads(r['actions'])==json.loads(gold['actions'])
                        and set(r['query'].split(','))==set(gold['query'].split(',')))
                    assert int(r['correct'])==int(match)
                    if not match:
                        failed.add(r['id'])
                assert {e['id'] for e in errors if e['mode']==mode}==failed
                assert len(truth)-len(failed)==m['correct']
                assert m['wrong_actions']==sum(r['id'] in failed and r['actions']!='{}' for r in current)
                times=sorted(float(r['ms']) for r in current)
                assert times[-1]==m['max'] and times[math.ceil(.95*len(times))-1]==m['p95']
                assert m['over500']==sum(t>500 for t in times)
                assert m['mean']==round(statistics.mean(times),3)
                print(f"{dataset:10} {mode:8} {m['correct']:4}/{m['count']:<4} {m['accuracy']:6.2f}%")
        assert len(set(summaries))==1
    assert not {r['text'] for r in read_rows(ROOT/'data/train.csv')} & sets
    for tag, mode in [('http','rules'),('http-laya','laya_policy'),('http-rooms','rules'),('http-rooms-laya','laya_policy')]:
        dataset='rooms' if 'rooms' in tag else 'test'
        http = json.loads((REPORTS/f'{tag}.json').read_text('utf8'))
        detail = read_rows(REPORTS/f'{tag}-timings.csv')
        assert http['mode']==mode
        assert [(r['id'],r['text']) for r in detail]==[(r['id'],r['text']) for r in read_rows(ROOT/f'data/{dataset}.csv')]
        assert len(detail)==http['count'] and sum(int(r['correct']) for r in detail)==http['correct']
        assert round(100*http['correct']/http['count'],2)==http['accuracy']
        durations=sorted(float(r['http_ms']) for r in detail)
        assert durations[-1]==http['max_ms'] and durations[math.ceil(.95*len(detail))-1]==http['p95_ms']
        assert sum(t>500 for t in durations)==http['over500']
    print('All checks passed.')


if __name__ == '__main__':
    audit()
