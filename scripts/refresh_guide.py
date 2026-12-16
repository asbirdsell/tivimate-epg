"""Combine independent XMLTV sources, retaining only unexpired schedules."""
import collections
import datetime as dt
import gzip
import json
import os
from pathlib import Path
import regional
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
    downloaded = ET.Element('tv')
    if Path('guide.next.xml').exists():
        try:
            downloaded = ET.parse('guide.next.xml').getroot()
        except ET.ParseError:
            print('::warning::Invalid direct guide, using regional feeds')
    programmes = future(downloaded)
    channels = {c.get('id'): c for c in downloaded.findall('channel')}
    cached = ET.Element('tv')
    if Path('guide.xml.gz').exists():
        with gzip.open('guide.xml.gz', 'rb') as f:
            cached = ET.parse(f).getroot()
    more_channels, more_programmes, sources = regional.collect(NOW, programmes)
    channels.update(more_channels)
    programmes.update(more_programmes)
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
            programmes[channel] = sorted(edges + programmes[channel], key=lambda p: regional.timestamp(p.get('start')))
            retained_programmes += len(edges)
    coverage = counts(programmes)
    total = sum(map(len, programmes.values()))
    assert fresh_channel_count >= 300 and total >= 1000 and coverage['canadian'] >= 120 and coverage['us'] >= 200 and coverage['uk'] >= 30, (
        f'Insufficient usable coverage after merging sources: {coverage}. Previous guide preserved.')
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
        'regional_feed_matches': sources, 'fresh_download_channels': fresh_channel_count,
        'fresh_download_coverage': fresh_counts, 'retained_cached_channels': len(retained),
        'retained_cached_programmes': retained_programmes,
        'degraded': any(fresh_counts[k] < n for k, n in [('canadian', 220), ('us', 850), ('uk', 160)]),
        'latest_programme_stop_utc': max(
            dt.datetime.strptime(p.get('stop'), '%Y%m%d%H%M%S %z')
            for ps in programmes.values() for p in ps).isoformat(),
    }
    status['upcoming_by_channel'] = {cid: len(programmes.get(cid, [])) for cid in
        ['TSN1.ca@SD', 'ExtraTVP-3886.ca', 'Sportsnet.ca@Ontario', 'ESPN.us@SD', 'BBCOne.uk@LondonHD']}
    status['channels_with_24h_horizon'] = sum(
        any(regional.timestamp(p.get('stop')) > NOW + dt.timedelta(hours=24) for p in reversed(ps))
        for ps in programmes.values())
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
