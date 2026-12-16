"""Read regional XMLTV files once and translate them to our existing channel IDs."""
import collections
import datetime as dt
import gzip
import re
import tempfile
import unicodedata
import urllib.request
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path

UTC = dt.timezone.utc
FMT = '%Y%m%d%H%M%S %z'
FEEDS = [
    ('ca', 'ca'), ('us', 'us'), ('uk', 'gb'),
    ('ca', 'canada'), ('us', 'unitedstates'), ('uk', 'unitedkingdom'),
]


def key(s):
    s = unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode().lower()
    s = re.sub(r'^(?:ca|us|uk|gb)\s*[-:]\s*', '', s)
    s = re.sub(r'\.(?:us|ca|uk|gb)$', '', s)
    s = s.replace('&', ' and ').replace('+', ' plus ')
    s = re.sub(r'[^a-z0-9]+', ' ', s)
    s = re.sub(r'\b(hd|sd|dv|usa|canada|national feed|feed|network eastern)\b', '', s)
    s = re.sub(r'\b(pacific|western)\b', 'west', s)
    s = re.sub(r'\beastern\b', 'east', s)
    return s.replace(' ', '')


def station(value):
    # Keep US subchannels distinct. Canadian relays are indexed by parent.
    m = re.fullmatch(r'([WKC][A-Z]{2,4})(?:-?(?:DT|TV|CD|LD|LP|HD|FM|CA|D))?-?(\d*)', value.upper())
    if m:
        call, sub = m.groups()
        return call + (sub if sub and sub != '1' and call[0] != 'C' else '')
    return ''


def candidates(cid, name):
    base, _, variant = cid.partition('@')
    base = base.split('.')[0]
    result = [key(name)]
    call = re.search(r'\(([WKC][A-Z]{2,4}(?:-[A-Z]+)?-?\d*)\)', name)
    if call and station(call[1]):
        result.append('call:' + station(call[1]))
        if call[1].startswith('C'):
            result.append(key(name[:call.start()] + ' ' + name[call.end():].split(',')[0]))
    if not base.startswith(('TVPassport-', 'ExtraTVP-')):
        suffix = re.sub(r'(HD|SD)$', '', variant)
        if suffix in ('UK', 'US', 'Canada', 'NorthAmerica', 'English'):
            suffix = ''
        result.append(key(base + ' ' + suffix))
        if suffix in ('', 'East', 'London'):
            result.append(key(base))
    if cid == 'ExtraTVP-3886.ca':
        result.extend(['aande', 'ae'])
    if cid == 'AE.us@East':
        result.extend(['aandeeast', 'aande', 'aandenetwork'])
    if cid == 'TVPassport-13808.ca':
        result.append('globaltoronto')
    if cid == 'TVPassport-3931.ca':
        result.append('ctvtoronto')
    return list(dict.fromkeys(k for k in result if k))


def source_keys(cid, names):
    base = re.sub(r'\.(ca2?|us2?|us_locals1|uk1?|gb)(@.*)?$', '', cid, flags=re.I)
    if cid.lower().endswith(('.ca', '.us')):
        # Canadian network IDs end in the originating callsign. US IDs
        # often concatenate the network with a local station (e.g. ABCWABC).
        aff = re.fullmatch(r'(?:ABC|CBS|FOX|NBC|CW|PBS|My|Univision|Telemundo|Local\d+)([WK][A-Z]{2,3})', base, re.I)
        ca = re.search(r'-(C[A-Z]{3})$', base)
        if aff or ca:
            yield 'call:' + (aff or ca)[1].upper()
        network = re.fullmatch(r'(ABC|CBS|Fox|NBC)(East|West)_?[WK][A-Z]{2,3}', base, re.I)
        if network:
            yield key(network[1] + network[2])
    for name in [base, *names]:
        name = re.sub(r'\.(?:us|ca|uk|gb)$', '', name, flags=re.I)
        name = re.sub(r'^(?:US|CA|UK|GB)\s*[-:]\s*', '', name)
        aff = re.match(r'^(?:ABC|CBS|FOX|NBC|CW|PBS|My Network|Univision|Telemundo|Local \d+) ([WK][A-Z]{2,3})(?: |$)', name, re.I)
        if aff:
            yield 'call:' + aff[1].upper()
        yield key(name)
        call = station(name.strip())
        if call:
            yield 'call:' + call
        for m in re.finditer(r'\b([WKC][A-Z]{2,4}(?:-(?:DT|TV|LD|CD))?\d*)\b', name):
            if station(m[1]) and ('-' in m[1] or '(' + m[1] + ')' in name):
                yield 'call:' + station(m[1])


@lru_cache(maxsize=65536)
def timestamp(s):
    s = s.strip()
    if re.fullmatch(r'\d{14}', s):
        s += ' +0000'
    return dt.datetime.strptime(s, FMT).astimezone(UTC)


def extract(stream, targets, now):
    index = collections.defaultdict(list)
    mapping = collections.defaultdict(list)
    shows = collections.defaultdict(list)
    horizon = now + dt.timedelta(hours=78)
    root = None
    ready = False
    for ev, e in ET.iterparse(stream, events=('start', 'end')):
        if root is None:
            root = e
            if root.tag != 'tv':
                raise ValueError('Not XMLTV')
        if ev != 'end':
            continue
        if e.tag == 'channel':
            cid = e.get('id', '')
            if not cid.lower().endswith(('.us', '.ca', '.gb', '.uk', '.ca2', '.us2', '.us_locals1')):
                root.clear()
                continue
            for k in set(source_keys(cid, [n.text or '' for n in e.findall('display-name')])):
                if k:
                    index[k].append(cid)
            root.clear()
        elif e.tag == 'programme':
            if not ready:
                for target, keys in targets.items():
                    for k in keys:
                        for option in index.get(k, []):
                            if target not in mapping[option]:
                                mapping[option].append(target)
                ready = True
            src = e.get('channel')
            if src in mapping and (e.findtext('title') or '').strip():
                try:
                    start, stop = timestamp(e.get('start', '')), timestamp(e.get('stop', ''))
                except ValueError:
                    root.clear()
                    continue
                if now < stop and start < horizon and start < stop <= start + dt.timedelta(days=1):
                    # Keep programme details while limiting remote images/credits and file size.
                    p = ET.Element('programme', start=start.strftime(FMT), stop=stop.strftime(FMT))
                    for tag in ['title', 'sub-title', 'desc', 'category', 'episode-num']:
                        val = e.findtext(tag)
                        if val:
                            ET.SubElement(p, tag).text = val.strip()[:1200]
                    shows[src].append((start, stop, p))
            root.clear()
    best = {}
    for src, entries in shows.items():
        entries.sort(key=lambda x: (x[0], x[1]))
        valid = []
        for row in entries:
            if not valid or row[0] >= valid[-1][1]:
                valid.append(row)
        for target in mapping[src]:
            score = (valid[0][0] <= now, valid[-1][1], len(valid))
            if target not in best or score > best[target][0]:
                best[target] = score, src, valid
    return best


def fetch(tag, targets, now):
    url = (f'https://iptv-epg.org/files/epg-{tag}.xml.gz' if len(tag) == 2
           else f'https://www.open-epg.com/files/{tag}.xml.gz')
    with tempfile.TemporaryFile() as buf:
        with urllib.request.urlopen(url, timeout=75) as remote:
            while data := remote.read(1024 * 256):
                if buf.tell() + len(data) > 240_000_000:
                    raise ValueError('Oversized feed')
                buf.write(data)
        buf.seek(0)
        with gzip.GzipFile(fileobj=buf) as stream:
            return extract(stream, targets, now)


def collect(now, existing):
    names = {c.get('xmltv_id'): c.text for fn in ['channels.xml', 'channels-extra.xml']
             for c in ET.parse(fn).getroot()}
    targets = {k: candidates(k, v) for k, v in names.items()}
    selected = {}
    stats = {}
    for region, tag in FEEDS:
        wanted = {k: v for k, v in targets.items() if ('.' + region in k or
                  (region == 'ca' and '.' not in k)) and k not in existing and
                  (k not in selected or selected[k][0][1] < now + dt.timedelta(hours=24)
                   or not selected[k][0][0])}
        if not wanted:
            continue
        try:
            result = fetch(tag, wanted, now)
        except Exception as exc:
            print(f'::warning::{tag} unavailable ({type(exc).__name__}: {str(exc)[:120]})')
            stats[tag] = None
            continue
        stats[tag] = len(result)
        print(f'{tag}: {len(result)} feeds with upcoming programmes', flush=True)
        for k, data in result.items():
            if k not in selected or data[0] > selected[k][0]:
                selected[k] = data
    channels, programmes = {}, {}
    for cid, (_, src, entries) in selected.items():
        c = ET.Element('channel', id=cid)
        ET.SubElement(c, 'display-name').text = names[cid]
        channels[cid] = c
        out = []
        for _, _, original in entries:
            p = ET.Element('programme', channel=cid, **original.attrib)
            p.extend(original)
            out.append(p)
        programmes[cid] = out
    return channels, programmes, stats