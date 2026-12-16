"""Build provider-compatible XMLTV with real, approximate and labelled gap data."""
import base64,collections,copy,datetime,gzip,json,pathlib
import xml.etree.ElementTree as E
from xml.sax.saxutils import quoteattr
now=datetime.datetime.now(datetime.timezone.utc)
channels={};programmes=collections.defaultdict(list);loaded=0
for file in ['guide.xml.gz','guide-extra.xml.gz']:
 if pathlib.Path(file).exists():
  r=E.fromstring(gzip.decompress(pathlib.Path(file).read_bytes()));loaded+=1
  # A regional feed and the supplemental grab may cover the same ID.
  # Select one timeline per channel, preferring current and longer coverage.
  batch=collections.defaultdict(list)
  for p in r.findall('programme'):
   batch[p.get('channel')].append(p)
  def quality(rows):
   intervals=[(datetime.datetime.strptime(p.get('start'),'%Y%m%d%H%M%S %z'),datetime.datetime.strptime(p.get('stop'),'%Y%m%d%H%M%S %z')) for p in rows]
   return (any(a<=now<b for a,b in intervals),max(b for a,b in intervals))
  for c in r.findall('channel'):
   k=c.get('id')
   if batch[k] and (not programmes[k] or quality(batch[k])>quality(programmes[k])):
    channels[k]=c
    programmes[k]=batch[k]
def date(s):return datetime.datetime.strptime(s,'%Y%m%d%H%M%S %z')
fresh={k for k,v in programmes.items() if any(date(p.get('stop'))>now for p in v)}
f=pathlib.Path('channel-matches.json.gz.b64')
if f.exists():rules=json.loads(gzip.decompress(base64.b64decode(f.read_bytes())))['entries']
else:
 rules=[]
 for source,v in json.loads(pathlib.Path('channel-aliases.json').read_text()).items():
  for target in [source]+v['aliases']:rules.append(dict(id=target,source=source,names=v['names'],kind='schedule',title=v['names'][0]))
network_backup={
 'Fox.us@East':'WNYW51.us@HD','Fox.us@West':'KTTV111.us@HD',
 'ABC.us@East':'WABCTV71.us@HD','ABC.us@West':'KABCTV71.us@HD',
 'NBC.us@East':'WNBC471.us@HD','NBC.us@West':'KNBC41.us@HD',
 'CBS.us@East':'WCBSTV21.us@HD','CBS.us@West':'KCBSTV21.us@HD',
 'ABC.us@Central':'WLSDT1.us@SD','NBC.us@Central':'WMAQTV51.us@HD',
 'ABC.us@Mountain':'KMGHTV71.us@HD','NBC.us@Mountain':'KUSA91.us@HD','CBS.us@Mountain':'KCNCTV41.us@HD'}
selected=[];used=set();counts=collections.Counter();regions=collections.defaultdict(collections.Counter)
for raw in rules:
 x=dict(raw);target=x['id']
 if target in used:raise ValueError('Duplicate channel ID')
 used.add(target);source=x.get('source')
 if source not in fresh:
  source=next((k for k in (x.get('fallback_source'),network_backup.get(source),network_backup.get(x.get('fallback_source'))) if k in fresh),None)
  if source in fresh:x['approximate']=True
  else:source=None
 if x['id']=='name-ecb5447261c2613db1a9':x['names']=x['names']+['CA: A and E']
 x['selected_source']=source
 kind=('approximate' if x.get('approximate') else 'schedule') if source else x.get('kind','unavailable')
 if not source and kind=='schedule':kind='unavailable'
 x['output_kind']=kind;counts[kind]+=1
 if target.startswith('name-'):regions[x.get('region','other')][kind]+=1
 selected.append(x)
for source in sorted({x['selected_source'] for x in selected if x['selected_source']}):
 if source not in used:selected.append(dict(id=source,selected_source=source,names=[],output_kind='schedule',title=source));used.add(source)
cache={};total=0
def real(x):
 source=x['selected_source'];shift=int(x.get('shift_minutes',0));approx=bool(x.get('approximate'));key=(source,shift,approx)
 if key not in cache:
  data=[];label=channels[source].findtext('display-name') or source
  for original in programmes[source]:
   if not approx and not shift:data.append(E.tostring(original,encoding='utf-8'));continue
   p=copy.deepcopy(original)
   if shift:
    for attr in ['start','stop']:p.set(attr,(date(p.get(attr))+datetime.timedelta(minutes=shift)).strftime('%Y%m%d%H%M%S %z'))
   if approx:
    d=p.find('desc')
    if d is None:d=E.SubElement(p,'desc')
    d.text=(d.text+'\n\n' if d.text else '')+'Approximate schedule from '+label+'. Regional programmes or timing may differ.'
   data.append(E.tostring(p,encoding='utf-8'))
  cache[key]=data
 before=('channel='+quoteattr(source)).encode();after=('channel='+quoteattr(x['id'])).encode()
 for b in cache[key]:yield b.replace(before,after,1)
def gap(x):
 kind=x['output_kind'];label=x.get('title') or x['names'][0]
 suffix={'continuous':'24/7 channel','event':'Event channel','unavailable':'Schedule unavailable'}.get(kind,'Schedule unavailable')
 desc={'continuous':'Continuous or on-demand-style channel. Individual episode titles and start times are not supplied.','event':'Event listings are not supplied. Check the broadcast for the event and start time.','unavailable':'No verified programme schedule is available for this feed. This block identifies the channel only.'}.get(kind,'No verified programme schedule is available.')
 start=now.replace(minute=0,second=0,microsecond=0)-datetime.timedelta(hours=1)
 for i in range(13):
  a=start+datetime.timedelta(hours=6*i);b=a+datetime.timedelta(hours=6)
  p=E.Element('programme',{'channel':x['id'],'start':a.strftime('%Y%m%d%H%M%S %z'),'stop':b.strftime('%Y%m%d%H%M%S %z')})
  E.SubElement(p,'title').text=label+' — '+suffix;E.SubElement(p,'desc').text=desc
  yield E.tostring(p,encoding='utf-8')
with gzip.open('guide-matched.xml.gz','wb',compresslevel=6) as f:
 f.write(b'<?xml version="1.0" encoding="UTF-8"?>\n<tv generator-info-name="iptv-org with provider matching">\n')
 for x in selected:
  source=x['selected_source'];c=E.Element('channel',{'id':x['id']})
  names=x['names'] or ([channels[source].findtext('display-name')] if source else [x.get('title',x['id'])])
  for name in dict.fromkeys(names):E.SubElement(c,'display-name').text=name
  if source:
   icon=channels[source].find('icon')
   if icon is not None:c.append(copy.deepcopy(icon))
  f.write(E.tostring(c,encoding='utf-8')+b'\n')
 for x in selected:
  for b in (real(x) if x['selected_source'] else gap(x)):f.write(b+b'\n');total+=1
 f.write(b'</tv>\n')
assert counts['schedule']+counts['approximate']>=100,'Real guide data unavailable'
status={'updated_utc':now.isoformat(),'xmltv_channel_entries':len(used),'programmes':total,'matched_entry_types':dict(counts),'channel_name_coverage_by_region':{k:dict(v) for k,v in regions.items()},'real_source_channels':len(fresh),'supplemental_source_present':loaded>1}
source_health={}
for label, file in [('primary','status.json'),('supplemental','status-extra.json')]:
 if pathlib.Path(file).exists():
  source_status=json.loads(pathlib.Path(file).read_text())
  updated=source_status.get('updated_utc')
  age=(now-datetime.datetime.fromisoformat(updated)).total_seconds()/3600 if updated else None
  source_health[label]={'updated_utc':updated,'age_hours':round(age,2) if age is not None else None,'degraded':source_status.get('degraded',False),'retained_cached_channels':source_status.get('retained_cached_channels',0)}
status['source_health']=source_health
status['spot_checks']={x['id']:x['selected_source'] for x in selected if x['id'] in ('TSN1.ca','AandE.ca','name-ecb5447261c2613db1a9','ESPN.us','BBCOne.uk')}
with gzip.open('guide-matched.xml.gz','rb') as xml:
 n=0
 for event,element in E.iterparse(xml):
  if element.tag=='programme':
   if element.get('channel') not in used:raise ValueError('Unknown programme channel')
   n+=1
   element.clear()
 if n!=total:raise ValueError('Incomplete matched output')
if pathlib.Path('guide-matched.xml.gz').stat().st_size>=95000000:raise ValueError('Matched guide too large')
status['degraded']=any(v['degraded'] or v['age_hours'] is None or v['age_hours']>30 for v in source_health.values()) or 'primary' not in source_health
if status['degraded']:print('::warning::Matched guide contains degraded or stale source coverage. See status-matched.json source_health.')
pathlib.Path('status-matched.json').write_text(json.dumps(status,indent=2)+'\n');print(json.dumps(status,indent=2))
