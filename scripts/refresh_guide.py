"""Retry incomplete downloads and preserve only unexpired cached schedules."""
import collections
import datetime as dt
import gzip
import json
import os
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

NOW = dt.datetime.now(dt.timezone.utc)


def future(root):
    result = collections.defaultdict(list)
    for p in root.findall('programme'):
        try:
            if dt.datetime.strptime(p.get('stop'), '%Y%m%d%H%M%S %z') > NOW:
                result[p.get('channel')].append(p)
        except (ValueError, TypeError):
            continue
    return result


def counts(programmes):
    return {region: sum('.' + suffix in c for c in programmes)
            for region, suffix in [('canadian', 'ca'), ('us', 'us'), ('uk', 'uk')]}


def main():
    downloaded = ET.parse('guide.next.xml').getroot()
    assert downloaded.tag == 'tv', 'Downloaded file is not XMLTV'
    programmes = future(downloaded)
    channels = {c.get('id'): c for c in downloaded.findall('channel')}
    cached = ET.Element('tv')
    previous = {}
    if Path('guide.xml.gz').exists():
        with gzip.open('guide.xml.gz', 'rb') as f:
            cached = ET.parse(f).getroot()
    if Path('status.json').exists():
        previous = json.loads(Path('status.json').read_text())
    targets = {k: max(minimum, int(previous.get(k + '_channels', 0) * .85))
               for k, minimum in [('canadian', 120), ('us', 200), ('uk', 30)]}
    attempts = 1
    for retry in range(2):
        if all(counts(programmes)[k] >= n for k, n in targets.items()):
            break
        config = ET.parse('channels.xml').getroot()
        for c in list(config):
            if c.get('xmltv_id') in programmes:
                config.remove(c)
        ET.ElementTree(config).write('channels-retry.xml', encoding='utf-8', xml_declaration=True)
        print(f'Retrying {len(config)} missing channel feeds; fresh coverage: {counts(programmes)}', flush=True)
        attempts += 1
        # A failed retry must not discard successful downloads from earlier attempts.
        try:
            result = subprocess.run([
                'npm', 'run', 'grab', '--', '--channels=../channels-retry.xml',
                '--output=../guide-retry.xml', '--days=3', '--maxConnections=2', '--timeout=30000'
            ], cwd='upstream', timeout=900, check=False)
        except subprocess.TimeoutExpired:
            print('Retry timed out; keeping successful earlier downloads', flush=True)
            continue
        if result.returncode or not Path('guide-retry.xml').exists():
            continue
        try:
            r = ET.parse('guide-retry.xml').getroot()
            assert r.tag == 'tv'
        except (ET.ParseError, AssertionError):
            print('Retry returned invalid XMLTV; keeping successful earlier downloads', flush=True)
            Path('guide-retry.xml').unlink()
            continue
        for c in r.findall('channel'):
            channels[c.get('id')] = c
        programmes.update(future(r))
        Path('guide-retry.xml').unlink()
    fresh_counts = counts(programmes)
    fresh_channel_count = len(programmes)
    retained = set()
    retained_programmes = 0
    old_channels = {c.get('id'): c for c in cached.findall('channel')}
    for channel, ps in future(cached).items():
        if channel not in programmes:
            programmes[channel] = ps
            channels[channel] = old_channels[channel]
            retained.add(channel)
            retained_programmes += len(ps)
        else:
            # UTC date rollover can make a new grab begin tomorrow locally.
            # Keep verified programmes before/after the newly downloaded window.
            first = min(dt.datetime.strptime(p.get('start'), '%Y%m%d%H%M%S %z') for p in programmes[channel])
            last = max(dt.datetime.strptime(p.get('stop'), '%Y%m%d%H%M%S %z') for p in programmes[channel])
            edges = [p for p in ps
                     if dt.datetime.strptime(p.get('stop'), '%Y%m%d%H%M%S %z') <= first
                     or dt.datetime.strptime(p.get('start'), '%Y%m%d%H%M%S %z') >= last]
            programmes[channel] = edges + programmes[channel]
            retained_programmes += len(edges)
    coverage = counts(programmes)
    total = sum(map(len, programmes.values()))
    assert total >= 1000 and coverage['canadian'] >= 120 and coverage['us'] >= 200 and coverage['uk'] >= 30, (
        f'Insufficient usable coverage after retries: {coverage}. Previous guide preserved.')
    root = ET.Element('tv', downloaded.attrib)
    for channel in sorted(programmes):
        root.append(channels[channel])
    for ps in programmes.values():
        root.extend(ps)
    with gzip.open('guide.xml.gz.next', 'wb') as f:
        ET.ElementTree(root).write(f, encoding='utf-8', xml_declaration=True)
    with gzip.open('guide.xml.gz.next', 'rb') as f:
        check = ET.parse(f).getroot()
    assert len(check.findall('programme')) == total, 'Compressed XMLTV validation failed'
    assert Path('guide.xml.gz.next').stat().st_size < 95_000_000, 'Compressed guide exceeds safe GitHub size'
    os.replace('guide.xml.gz.next', 'guide.xml.gz')
    status = {
        'updated_utc': NOW.isoformat(), 'channels_with_future_listings': len(programmes),
        **{k + '_channels': v for k, v in coverage.items()},
        'future_programmes': total, 'total_programmes': total,
        'download_attempts': attempts, 'fresh_download_channels': fresh_channel_count,
        'fresh_download_coverage': fresh_counts, 'retained_cached_channels': len(retained),
        'retained_cached_programmes': retained_programmes,
        'degraded': bool(retained) or any(fresh_counts[k] < n for k, n in targets.items()),
        'latest_programme_stop_utc': max(
            dt.datetime.strptime(p.get('stop'), '%Y%m%d%H%M%S %z')
            for ps in programmes.values() for p in ps).isoformat(),
    }
    Path('status.json').write_text(json.dumps(status, indent=2) + '\n')
    report = json.dumps(status, indent=2)
    print(report)
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as f:
            f.write('Guide publication status\n\n```json\n' + report + '\n```\n')
    if status['degraded']:
        print('::warning::Some source feeds are incomplete. Only still-valid cached listings were retained; see status.json.')


if __name__ == '__main__':
    main()
